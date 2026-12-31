"""Architecture regression tests; no real LLM or model download."""
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from app.ai.indexing import product_index, vector_store
from app.ai.indexing.product_index import get_index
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
from app.ai.retrieval.documents.factory import RetrievalStrategyFactory
from app.ai.retrieval.documents.pipeline import DocumentRetrievalPipeline
from app.ai.retrieval.documents.registry import STRATEGY_REGISTRY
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


@pytest.mark.parametrize("collection_setting", ["QDRANT_COLLECTION", "QDRANT_KNOWLEDGE_COLLECTION"])
def test_shared_collection_check_rejects_wrong_vector_dimension(test_semantic_index, collection_setting):
    from qdrant_client.models import Distance, VectorParams

    resources = test_semantic_index.resources
    collection = getattr(settings, collection_setting)
    resources.client.create_collection(
        collection_name=collection,
        vectors_config=VectorParams(size=5, distance=Distance.COSINE),
    )
    with pytest.raises(RuntimeError, match="does not match the embedding model"):
        if collection_setting == "QDRANT_COLLECTION":
            test_semantic_index.upsert([{"id": 1, "name": "Laptop"}])
        else:
            index_chunks([{"chunk_id": "a:1", "section": "Return", "text": "Returns", "source": "a"}])


@pytest.mark.asyncio
async def test_lifespan_closes_shared_client_and_recreates_on_next_use(monkeypatch):
    from app.main import app
    import qdrant_client

    # The autouse test fixture normally replaces these getters.
    monkeypatch.setattr(vector_store, "get_vector_resources", get_vector_resources)
    monkeypatch.setattr(product_index, "get_index", get_index)
    monkeypatch.setattr(vector_store, "_resources", None)
    monkeypatch.setattr(product_index, "_index", None)
    clients = [Mock(), Mock()]
    client_loader = Mock(side_effect=clients)
    model_loader = Mock(return_value=Mock())
    monkeypatch.setattr(qdrant_client, "QdrantClient", client_loader)
    monkeypatch.setattr(vector_store, "load_embedding_model", model_loader)

    # Starting and stopping without AI use must not load anything.
    async with app.router.lifespan_context(app):
        client_loader.assert_not_called()
    model_loader.assert_not_called()
    client_loader.assert_not_called()

    async with app.router.lifespan_context(app):
        first = product_index.get_index()
        shared = get_vector_resources()
        assert first.resources is shared
        assert product_index.get_index() is first
        assert shared.client is clients[0]
        clients[0].close.assert_not_called()

    clients[0].close.assert_called_once()
    assert product_index._index is None
    assert vector_store._resources is None
    product_index.close_indexes()  # Repeated cleanup is harmless.
    clients[0].close.assert_called_once()

    async with app.router.lifespan_context(app):
        second = product_index.get_index()
        assert second is not first
        assert second.resources is get_vector_resources()
        assert second.client is clients[1]
    clients[1].close.assert_called_once()
    assert model_loader.call_count == client_loader.call_count == 2


@pytest.mark.asyncio
async def test_shutdown_releases_local_qdrant_disk_lock(monkeypatch, tmp_path):
    from app.main import app
    from qdrant_client import QdrantClient

    monkeypatch.setattr(vector_store, "get_vector_resources", get_vector_resources)
    monkeypatch.setattr(vector_store, "_resources", None)
    monkeypatch.setattr(product_index, "_index", None)
    monkeypatch.setattr(settings, "QDRANT_URL", "")
    monkeypatch.setattr(settings, "QDRANT_PATH", str(tmp_path / "qdrant"))
    monkeypatch.setattr(vector_store, "load_embedding_model", Mock())

    async with app.router.lifespan_context(app):
        resources = get_vector_resources()
        assert resources.client.get_collections().collections == []

    # A fresh client must be able to open the same disk directory.
    reopened = QdrantClient(path=settings.QDRANT_PATH)
    try:
        assert reopened.get_collections().collections == []
    finally:
        reopened.close()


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
        llm=None,
        backend=backend,
        selector=selector,
        registry={"direct": AlternativeDirectStrategy},
    )
    assert pipeline.factory.backend is backend
    trace, chunks = await pipeline.retrieve("q")
    assert trace.strategy == "direct"
    assert chunks == [chunk]
    searcher.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("use_reranker", [False, True])
async def test_product_rag_works_with_both_retrievers(monkeypatch, admin_client, use_reranker):
    monkeypatch.setattr(settings, "PRODUCT_RAG_USE_RERANKER", use_reranker)
    llm = Mock(chat=AsyncMock(side_effect=[
        '{"query":"laptop","brand":"HP","max_price":80000}',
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
    assert data["search_parameters"]["q"] == "laptop"
    assert llm.chat.await_args_list[0].kwargs["schema"]["required"] == ["query"]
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


def test_factory_creates_only_selected_strategy(monkeypatch):
    created = []

    class TrackedDirect(RetrievalStrategy):
        def __init__(self, backend, llm=None):
            super().__init__(backend, llm)
            created.append("direct")

        async def retrieve(self, request):
            raise NotImplementedError

    class TrackedMulti(RetrievalStrategy):
        def __init__(self, backend, llm=None):
            super().__init__(backend, llm)
            created.append("multi_query")

        async def retrieve(self, request):
            raise NotImplementedError

    backend, llm = Mock(), Mock()
    factory = RetrievalStrategyFactory(
        backend, llm, registry={"direct": TrackedDirect, "multi_query": TrackedMulti}
    )
    assert created == []
    strategy = factory.create("multi_query")
    assert isinstance(strategy, TrackedMulti)
    assert strategy.backend is backend
    assert strategy.llm is llm
    assert created == ["multi_query"]
    with pytest.raises(KeyError):
        factory.create("decomposition")
    assert created == ["multi_query"]


def test_pipeline_initialization_does_not_instantiate_strategies(monkeypatch):
    constructors = {
        name: Mock(side_effect=AssertionError("Strategy constructed before selection"))
        for name in STRATEGY_REGISTRY
    }
    for name, constructor in constructors.items():
        monkeypatch.setitem(STRATEGY_REGISTRY, name, constructor)

    pipeline = DocumentRetrievalPipeline(Mock())
    assert isinstance(pipeline.factory, RetrievalStrategyFactory)
    for constructor in constructors.values():
        constructor.assert_not_called()


@pytest.mark.parametrize("name", ["direct", "decomposition", "multi_query", "hyde"])
def test_default_registry_supplies_concrete_strategy(name):
    backend, llm = Mock(), Mock()
    strategy = RetrievalStrategyFactory(backend, llm).create(name)
    assert type(strategy) is STRATEGY_REGISTRY[name]
    assert isinstance(strategy, RetrievalStrategy)
    assert strategy.backend is backend
    assert strategy.llm is llm
