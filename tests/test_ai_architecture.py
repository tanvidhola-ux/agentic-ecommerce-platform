"""Architecture regression tests; no real LLM or model download."""
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from app.ai.indexing import product_index, vector_store
from app.ai.indexing.vector_store import get_vector_resources
from app.ai.indexing.knowledge_index import index_chunks, search_documents
from app.ai.ingestion.chunker import chunk_document
from app.ai.ingestion.loader import load_document
from app.ai.rag import product
from app.ai.ranking import reranker
from app.ai.retrieval.documents.base import (
    CandidateGroup, RetrievalPlan, RetrievalResult, RetrievalStrategy,
)
from app.ai.retrieval.documents.backend import DocumentSearchBackend
from app.ai.retrieval.documents.pipeline import DocumentRetrievalPipeline
from app.ai.schemas import DocumentRetrievalTrace
from app.core.config import settings


def test_lazy_resources_shared_between_indexes(monkeypatch, test_semantic_index):
    # Restore the actual getter for this test, but inject model/client creators.
    import qdrant_client

    monkeypatch.setattr(vector_store, "get_vector_resources", get_vector_resources)
    monkeypatch.setattr(vector_store, "_resources", None)
    model_loader = Mock(return_value=test_semantic_index.model)
    client_loader = Mock(return_value=test_semantic_index.client)
    monkeypatch.setattr(vector_store, "load_embedding_model", model_loader)
    monkeypatch.setattr(qdrant_client, "QdrantClient", client_loader)

    products = product_index.QdrantSemanticIndex()
    products.upsert([{"id": 1, "name": "Laptop"}])
    chunks = [
        {"chunk_id": "return.md:1", "source": "return.md",
         "section": "Return", "text": "Laptop can be returned"}
    ]
    index_chunks(chunks)
    assert search_documents("laptop")[0]["chunk_id"] == "return.md:1"
    assert products.search("laptop", [1], 1) == [(1, 1.0)]
    assert products.resources is vector_store.get_vector_resources()
    assert products.lock is vector_store.get_vector_resources().lock
    model_loader.assert_called_once()
    client_loader.assert_called_once()


@pytest.mark.asyncio
async def test_pipeline_dispatches_injected_strategy_without_algorithm_logic():
    chunk = {"chunk_id": "policy:1", "score": 0.9}

    class AlternativeDirectStrategy(RetrievalStrategy):
        async def retrieve(self, request):
            return RetrievalResult(
                DocumentRetrievalTrace(
                    strategy="direct", search_queries=[request.question], reason="test"
                ),
                [CandidateGroup(request.question, [chunk], limit=3)],
            )

    selector = Mock(
        select=AsyncMock(return_value=RetrievalPlan("direct", ("q",), "test")),
        fallback=Mock(return_value=None),
    )
    searcher = Mock()
    backend = DocumentSearchBackend(searcher=searcher)
    pipeline = DocumentRetrievalPipeline(
        selector, {"direct": AlternativeDirectStrategy()}, backend
    )
    trace, chunks = await pipeline.retrieve("q")
    assert trace.strategy == "direct"
    assert chunks == [chunk]
    searcher.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("use_reranker", [False, True])
async def test_product_rag_works_with_both_retrievers(monkeypatch, admin_client, use_reranker):
    monkeypatch.setattr(settings, "PRODUCT_RAG_USE_RERANKER", use_reranker)
    llm = Mock(chat=AsyncMock(side_effect=[
        '{"q":"laptop","brand":"HP","max_price":80000}',
        "HP Laptop is available.",
    ]))
    monkeypatch.setattr(product, "OllamaClient", lambda: llm)
    model = Mock(predict=Mock(return_value=[2.0]))
    monkeypatch.setattr(reranker, "get_reranker_model", lambda: model)
    category = await admin_client.post("/api/v1/catalog/categories", json={
        "name": "Laptops", "slug": "laptops",
    })
    assert category.status_code == 201
    created = await admin_client.post("/api/v1/catalog/products", json={
        "name": "HP Laptop", "slug": "hp-laptop", "price": 74990, "stock": 5,
        "category_id": category.json()["id"], "brand": "HP", "is_available": True,
    })
    assert created.status_code == 201
    response = await admin_client.post("/api/v1/ai/rag", json={
        "message": "HP laptop under 80000"
    })
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["answer"] == "HP Laptop is available."
    assert [item["id"] for item in data["products"]] == [created.json()["id"]]
    if use_reranker:
        assert data["products"][0]["reranker_score"] == 2.0
        model.predict.assert_called_once()
    else:
        model.predict.assert_not_called()


def test_ingestion_keeps_original_citation_chunk_ids():
    knowledge_base = Path(__file__).resolve().parents[1] / "knowledge_base"
    chunks = []
    for path in sorted(knowledge_base.glob("*.md")):
        chunks.extend(chunk_document(load_document(path), path.name))
    assert [chunk["chunk_id"] for chunk in chunks] == [
        "return_policy.md:1", "return_policy.md:2", "return_policy.md:3",
        "return_policy.md:4", "shipping_policy.md:1", "shipping_policy.md:2",
        "shipping_policy.md:3",
    ]
