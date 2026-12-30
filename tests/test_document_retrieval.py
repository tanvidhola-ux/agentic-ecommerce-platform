"""No Ollama, model downloads, local index, or external network needed."""
import json
from unittest.mock import AsyncMock, Mock

import pytest

from app.ai.rag import document as doc
from app.ai.retrieval.documents import backend
from app.ai.retrieval.documents.pipeline import DocumentRetrievalPipeline
from app.ai.query.expansion import generate_query_variations
from app.ai.ranking.fusion import fuse_document_rankings
from app.core.config import settings
from app.ai.indexing.knowledge_index import index_chunks, search_documents
from app.ai.query.decomposition import plan_document_query


def plan(strategy, *requirements):
    return json.dumps({
        "strategy": strategy,
        "requirements": [
            {"topic": topic, "search_query": question}
            for topic, question in requirements
        ],
    })


def hit(identifier, section="Refund Processing", score=0.8):
    return {
        "chunk_id": identifier,
        "source": "return_policy.md",
        "section": section,
        "text": f"Policy text for {section}",
        "score": score,
    }


@pytest.fixture(autouse=True)
def settings_for_test(monkeypatch):
    monkeypatch.setattr(settings, "DOCUMENT_RAG_RETRIEVAL_MODE", "auto")
    monkeypatch.setattr(settings, "DOCUMENT_RAG_USE_RERANKER", False)
    monkeypatch.setattr(settings, "DOCUMENT_RAG_MULTI_QUERY_MIN_SCORE", None)
    monkeypatch.setattr(settings, "DOCUMENT_RAG_USE_EVIDENCE_EVALUATOR", False)
    monkeypatch.setattr(settings, "DOCUMENT_RAG_USE_ANSWER_VERIFIER", False)
    monkeypatch.setattr(settings, "JUDGE_MODEL", None)


@pytest.mark.asyncio
async def test_original_kept_and_duplicate_variation_removed():
    llm = Mock(chat=AsyncMock(return_value=json.dumps({
        "queries": ["  WHEN WILL I GET MY MONEY BACK? ", "Refund processing time"]
    })))
    queries = await generate_query_variations("When will I get my money back?", llm)
    assert queries == ["When will I get my money back?", "Refund processing time"]


def test_rrf_uses_rank_not_score_and_deduplicates():
    refund, return_policy = hit("refund", score=0.2), hit("return", score=0.9)
    results = fuse_document_rankings([
        ("original", [return_policy, refund, refund]),
        ("variant 1", [refund, return_policy]),
        ("variant 2", [refund]),
    ], 3)
    assert [r["chunk_id"] for r in results] == ["refund", "return"]
    assert results[0]["rrf_score"] == pytest.approx(1/62 + 2/61, abs=1e-6)
    assert results[0]["retrieval_query"] == "original"
    assert results[0]["score"] == 0.2


@pytest.mark.asyncio
async def test_simple_question_auto_direct(monkeypatch):
    llm = Mock(chat=AsyncMock(return_value=plan(
        "direct", ("Refund Processing", "Refund period?")
    )))
    search = Mock(return_value=[hit("refund")])
    monkeypatch.setattr(backend, "search_documents", search)
    trace, chunks = await DocumentRetrievalPipeline(llm).retrieve("Refund period?")
    assert trace.strategy == "direct"
    assert trace.search_queries == ["Refund period?"]
    assert trace.reason == "single_requirement"
    search.assert_called_once_with("Refund period?", 3)
    assert chunks[0]["retrieval_query"] == "Refund period?"
    assert llm.chat.await_count == 1


@pytest.mark.asyncio
async def test_multiple_explicit_requirements_override_model():
    # Simulate the precise failure the real Qwen run showed.
    llm = Mock(chat=AsyncMock(return_value=plan(
        "direct",
        ("Return Eligibility", "Return laptop after 6 days without a box?"),
        ("Refund Processing", "Refund duration?"),
    )))
    strategy, queries = await plan_document_query(
        "Can I return a laptop after six days without its original packaging, and how long will the refund take?",
        llm,
    )
    assert strategy == "decomposition"
    assert len(queries) == 3
    assert any("packaging" in q for q in queries)


@pytest.mark.asyncio
async def test_decomposition_keeps_coverage_and_reranks_per_requirement(monkeypatch):
    monkeypatch.setattr(settings, "DOCUMENT_RAG_USE_RERANKER", True)
    llm = Mock(chat=AsyncMock(return_value=plan(
        "decomposition",
        ("Delivery Time", "Delivery duration?"),
        ("Order Tracking", "How to track an order?"),
    )))
    search = Mock(side_effect=[
        [hit("common"), hit("delivery")],
        [hit("common"), hit("tracking")],
    ])
    rerank = Mock(side_effect=lambda query, chunks, limit: list(reversed(chunks))[:limit])
    monkeypatch.setattr(backend, "search_documents", search)
    monkeypatch.setattr(backend, "rerank_documents", rerank)
    trace, chunks = await DocumentRetrievalPipeline(llm).retrieve(
        "How long does delivery take, and how do I track it?"
    )
    assert trace.strategy == "decomposition"
    assert [c["chunk_id"] for c in chunks] == ["delivery", "common", "tracking"]
    assert [c.args[1] for c in search.call_args_list] == [10, 10]
    assert rerank.call_count == 2
    assert llm.chat.await_count == 1  # not expanded for each subquery


@pytest.mark.asyncio
async def test_auto_multi_query_and_original_retained(monkeypatch):
    llm = Mock(chat=AsyncMock(side_effect=[
        plan("multi_query", ("Refund Processing", "Money back?")),
        json.dumps({"queries": ["Refund duration", "Refund credit timing"]}),
    ]))
    search = Mock(side_effect=[
        [hit("other"), hit("refund")],
        [hit("refund"), hit("other")],
        [hit("refund")],
    ])
    monkeypatch.setattr(backend, "search_documents", search)
    trace, chunks = await DocumentRetrievalPipeline(llm).retrieve("Money back?")
    assert trace.strategy == "multi_query"
    assert trace.search_queries == ["Money back?", "Refund duration", "Refund credit timing"]
    assert chunks[0]["chunk_id"] == "refund"
    assert search.call_count == 3
    assert llm.chat.await_count == 2


@pytest.mark.asyncio
async def test_auto_weak_similarity_fallback_reuses_initial_search(monkeypatch):
    monkeypatch.setattr(settings, "DOCUMENT_RAG_MULTI_QUERY_MIN_SCORE", 0.4)
    llm = Mock(chat=AsyncMock(side_effect=[
        plan("direct", ("Refund Processing", "Refund period?")),
        json.dumps({"queries": ["Refund timeline", "Refund credit duration"]}),
    ]))
    search = Mock(side_effect=[
        [hit("other", score=0.2)],
        [hit("refund", score=0.7)],
        [hit("refund", score=0.7)],
    ])
    monkeypatch.setattr(backend, "search_documents", search)
    trace, chunks = await DocumentRetrievalPipeline(llm).retrieve("Refund period?")
    assert trace.strategy == "multi_query"
    assert trace.reason == "low_initial_similarity"
    assert [c.args[0] for c in search.call_args_list] == [
        "Refund period?", "Refund timeline", "Refund credit duration"
    ]
    assert chunks[0]["chunk_id"] == "refund"


@pytest.mark.asyncio
async def test_no_uncalibrated_threshold_by_default(monkeypatch):
    llm = Mock(chat=AsyncMock(return_value=plan(
        "direct", ("Refund Processing", "Refund period?")
    )))
    monkeypatch.setattr(backend, "search_documents", Mock(return_value=[hit("refund", score=0.1)]))
    trace, _ = await DocumentRetrievalPipeline(llm).retrieve("Refund period?")
    assert trace.strategy == "direct"
    assert llm.chat.await_count == 1


@pytest.mark.asyncio
async def test_auto_empty_search_fallback(monkeypatch):
    llm = Mock(chat=AsyncMock(side_effect=[
        plan("direct", ("Delivery Time", "Delivery?")),
        json.dumps({"queries": ["Shipping duration"]}),
    ]))
    search = Mock(side_effect=[[], [hit("delivery")]])
    monkeypatch.setattr(backend, "search_documents", search)
    trace, chunks = await DocumentRetrievalPipeline(llm).retrieve("Delivery?")
    assert trace.reason == "empty_initial_results"
    assert chunks[0]["chunk_id"] == "delivery"


@pytest.mark.asyncio
async def test_forced_direct_bypasses_planning_and_empty_is_safe(monkeypatch):
    monkeypatch.setattr(settings, "DOCUMENT_RAG_RETRIEVAL_MODE", "direct")
    llm = Mock(chat=AsyncMock())
    monkeypatch.setattr(backend, "search_documents", Mock(return_value=[]))
    response = await doc.DocumentRAGService(llm).chat("Unknown information?")
    assert response.retrieval.strategy == "direct"
    assert not response.sources
    llm.chat.assert_not_awaited()


@pytest.mark.asyncio
async def test_invalid_expansion_preserves_initial_results(monkeypatch):
    monkeypatch.setattr(settings, "DOCUMENT_RAG_MULTI_QUERY_MIN_SCORE", 0.4)
    llm = Mock(chat=AsyncMock(side_effect=[
        plan("direct", ("Refund Processing", "Refund period?")),
        '{"queries": []}',
    ]))
    search = Mock(return_value=[hit("refund", score=0.2)])
    monkeypatch.setattr(backend, "search_documents", search)
    trace, chunks = await DocumentRetrievalPipeline(llm).retrieve("Refund period?")
    search.assert_called_once()
    assert trace.strategy == "direct"
    assert trace.reason == "invalid_query_expansion"
    assert chunks[0]["chunk_id"] == "refund"


@pytest.mark.asyncio
async def test_invalid_plan_falls_back_to_original(monkeypatch):
    llm = Mock(chat=AsyncMock(return_value="invalid json"))
    search = Mock(return_value=[hit("refund")])
    monkeypatch.setattr(backend, "search_documents", search)
    trace, chunks = await DocumentRetrievalPipeline(llm).retrieve("Refund period?")
    assert trace.strategy == "direct"
    assert trace.reason == "invalid_plan"
    search.assert_called_once_with("Refund period?", 3)
    assert chunks


@pytest.mark.asyncio
async def test_forced_multi_query_uses_reranker_and_exposes_trace(monkeypatch, user_client):
    monkeypatch.setattr(settings, "DOCUMENT_RAG_RETRIEVAL_MODE", "multi_query")
    monkeypatch.setattr(settings, "DOCUMENT_RAG_USE_RERANKER", True)
    llm = Mock(chat=AsyncMock(side_effect=[
        json.dumps({"queries": ["Refund processing time", "Refund credit timing"]}),
        "Refund details are available [S1].",
    ]))
    monkeypatch.setattr(doc, "OllamaClient", lambda: llm)
    search = Mock(return_value=[hit("refund"), hit("other")])
    monkeypatch.setattr(backend, "search_documents", search)
    rerank = Mock(side_effect=lambda q, chunks, n: [
        {**c, "reranker_score": 2.0} for c in chunks[:n]
    ])
    monkeypatch.setattr(backend, "rerank_documents", rerank)

    response = await user_client.post(
        "/api/v1/ai/document-rag", json={"message": "Money back?"}
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["retrieval"]["strategy"] == "multi_query"
    assert data["retrieval"]["reason"] == "forced_multi_query"
    assert data["retrieval"]["search_queries"][0] == "Money back?"
    assert search.call_count == 3
    assert all(c.args[1] == 10 for c in search.call_args_list)
    rerank.assert_called_once()
    assert data["sources"][0]["rrf_score"] is not None
    assert data["sources"][0]["reranker_score"] == 2.0
    assert llm.chat.await_count == 2  # expansion, generation; no planner call
    context = json.loads(llm.chat.await_args_list[-1].args[0][-1]["content"])
    assert context["question"] == "Money back?"
    assert all(set(c) == {"citation_id", "source", "section", "text"} for c in context["context"])


@pytest.mark.asyncio
async def test_duplicate_expansions_are_reported_as_direct(monkeypatch):
    monkeypatch.setattr(settings, "DOCUMENT_RAG_RETRIEVAL_MODE", "multi_query")
    llm = Mock(chat=AsyncMock(return_value=json.dumps({
        "queries": ["Refund period?", "REFUND PERIOD?"]
    })))
    search = Mock(return_value=[hit("refund")])
    monkeypatch.setattr(backend, "search_documents", search)
    trace, chunks = await DocumentRetrievalPipeline(llm).retrieve("Refund period?")
    assert trace.strategy == "direct"
    assert trace.reason == "no_distinct_variations"
    search.assert_called_once_with("Refund period?", 3)
    assert "rrf_score" not in chunks[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["auto", "decomposition"])
async def test_multiple_requirements_use_decomposition(monkeypatch, mode):
    monkeypatch.setattr(settings, "DOCUMENT_RAG_RETRIEVAL_MODE", mode)
    llm = Mock(chat=AsyncMock(return_value=plan(
        "decomposition",
        ("Delivery Time", "Delivery duration?"),
        ("Order Tracking", "How to track an order?"),
    )))
    search = Mock(side_effect=[[hit("delivery")], [hit("tracking")]])
    monkeypatch.setattr(backend, "search_documents", search)
    trace, chunks = await DocumentRetrievalPipeline(llm).retrieve(
        "How long does delivery take, and how do I track it?"
    )
    assert trace.strategy == "decomposition"
    assert [c["chunk_id"] for c in chunks] == ["delivery", "tracking"]


@pytest.mark.asyncio
async def test_forced_decomposition_single_requirement_uses_direct(monkeypatch):
    monkeypatch.setattr(settings, "DOCUMENT_RAG_RETRIEVAL_MODE", "decomposition")
    llm = Mock(chat=AsyncMock(return_value=plan(
        "decomposition", ("Refund Processing", "Refund period?")
    )))
    search = Mock(return_value=[hit("refund")])
    monkeypatch.setattr(backend, "search_documents", search)
    trace, _ = await DocumentRetrievalPipeline(llm).retrieve("Refund period?")
    assert trace.strategy == "direct"
    assert trace.reason == "single_requirement"
    search.assert_called_once_with("Refund period?", 3)


def test_index_incremental_and_model_filter(test_semantic_index):
    from qdrant_client.models import PointStruct
    from uuid import uuid4
    chunks = [
        {"chunk_id": "policy.md:1", "source": "policy.md", "section": "Return", "text": "laptop refund"},
        {"chunk_id": "policy.md:2", "source": "policy.md", "section": "Shipping", "text": "coffee delivery"},
    ]
    assert index_chunks(chunks)["embedded"] == 2
    assert index_chunks(chunks)["unchanged"] == 2
    edited = [{**chunks[0], "text": "laptop refunds updated"}]
    assert index_chunks(edited) == {"total": 1, "embedded": 1, "unchanged": 0, "deleted": 1}
    # A point from an incompatible embedding model must not be retrieved.
    test_semantic_index.client.upsert(
        collection_name=settings.QDRANT_KNOWLEDGE_COLLECTION,
        points=[PointStruct(id=str(uuid4()), vector=[0., 1., 0.], payload={
            "chunk_id": "legacy", "source": "legacy.md", "section": "Return",
            "text": "old embedding", "embedding_model": "different-model",
        })],
        wait=True,
    )
    assert [r["chunk_id"] for r in search_documents("laptop", 5)] == ["policy.md:1"]
