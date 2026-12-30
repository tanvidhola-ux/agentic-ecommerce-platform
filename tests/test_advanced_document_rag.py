"""Tests for optional HyDE, bounded correction, verification and offline metrics."""
import json
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from pydantic import ValidationError

from app.ai.evaluation.citations import INSUFFICIENT_INFORMATION, citation_error
from app.ai.evaluation.schemas import EvidenceAssessment
from app.ai.llm.client import OllamaClient
from app.ai.rag.document import DocumentRAGService
from app.ai.retrieval.documents.backend import DocumentSearchBackend
from app.ai.retrieval.documents.base import RetrievalPlan, RetrievalRequest
from app.ai.retrieval.documents.hyde import HyDERetrievalStrategy
from app.ai.retrieval.documents.pipeline import DocumentRetrievalPipeline
from app.ai.schemas import DocumentRetrievalTrace
from app.core.config import settings
from evaluation.document_rag_metrics import GenerationJudgment, generation_metrics, retrieval_metrics
from evaluation.evaluate_document_rag import judge_answer


@pytest.fixture(autouse=True)
def config(monkeypatch):
    monkeypatch.setattr(settings, "DOCUMENT_RAG_RETRIEVAL_MODE", "direct")
    monkeypatch.setattr(settings, "DOCUMENT_RAG_USE_RERANKER", False)
    monkeypatch.setattr(settings, "DOCUMENT_RAG_USE_EVIDENCE_EVALUATOR", False)
    monkeypatch.setattr(settings, "DOCUMENT_RAG_USE_ANSWER_VERIFIER", False)
    monkeypatch.setattr(settings, "JUDGE_MODEL", None)


def hit(id, section, text, source="return_policy.md"):
    return {"chunk_id": id, "section": section, "text": text, "score": 0.5, "source": source}


RETURN = hit("return", "Return Eligibility", "Electronics can be returned within 7 days.")
PACKAGING = hit("packaging", "Packaging Requirements", "Original packaging is required.")
REFUND = hit("refund", "Refund Processing", "Approved refunds take 5–7 business days.")
HYPOTHETICAL = "Imagined policy says all customers have a mobile app."
QUESTION = "What are the return window and packaging requirements?"


def trace(question=QUESTION):
    return DocumentRetrievalTrace(strategy="direct", search_queries=[question], reason="test")


def assessment(status, queries=()):
    return json.dumps({"status": status, "missing_queries": list(queries)})


def verification(*, passed=True):
    return json.dumps({
        "grounded": passed, "relevant": True, "complete": True,
        "citations_supported": passed, "issues": [] if passed else ["Claim is not supported."],
    })


def mocked_retrieval(chunks, extra=()):
    return Mock(
        retrieve=AsyncMock(return_value=(trace(), list(chunks))),
        retrieve_missing=AsyncMock(return_value=list(extra)),
    )


@pytest.mark.asyncio
async def test_hyde_forced_registry_fuses_and_reranks_original(monkeypatch):
    monkeypatch.setattr(settings, "DOCUMENT_RAG_RETRIEVAL_MODE", "hyde")
    llm = Mock(chat=AsyncMock(side_effect=[
        json.dumps({"hypothetical_document": HYPOTHETICAL}), "Track the order via order history [S1].",
    ]))
    tracking = hit("track", "Order Tracking", "Track through order history.", "shipping_policy.md")
    searcher = Mock(side_effect=[[RETURN, tracking], [tracking]])
    reranker = Mock(side_effect=lambda q, chunks, n: chunks[:n])
    backend = DocumentSearchBackend(use_reranker=True, searcher=searcher, reranker=reranker)
    pipeline = DocumentRetrievalPipeline(llm, backend=backend)
    service = DocumentRAGService(llm, pipeline)
    question = "Where is my parcel?"
    response = await service.chat(question)
    assert response.retrieval.strategy == "hyde"
    assert response.retrieval.search_queries == [question, HYPOTHETICAL]
    assert [c.args for c in searcher.call_args_list] == [(question, 10), (HYPOTHETICAL, 10)]
    assert reranker.call_args.args[0] == question
    context = json.loads(llm.chat.await_args_list[-1].args[0][-1]["content"])
    assert context["question"] == question
    assert HYPOTHETICAL not in json.dumps(context)
    assert all(s.text != HYPOTHETICAL for s in response.sources)
    assert response.sources[0].section == "Order Tracking"


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_output", ["not JSON", '{"hypothetical_document":"Where is my parcel?"}'])
async def test_hyde_invalid_or_duplicate_uses_direct_and_preserves_candidates(bad_output):
    llm = Mock(chat=AsyncMock(return_value=bad_output))
    backend = DocumentSearchBackend(searcher=Mock())
    question = "Where is my parcel?"
    result = await HyDERetrievalStrategy(backend, llm).retrieve(
        RetrievalRequest(question, RetrievalPlan("hyde", (question,), "test"), [RETURN])
    )
    assert result.trace.strategy == "direct"
    assert result.groups[0].candidates == [RETURN]
    backend.searcher.assert_not_called()


@pytest.mark.asyncio
async def test_missing_retrieval_bypasses_planner_and_limits_to_three():
    llm = Mock(chat=AsyncMock())
    backend = DocumentSearchBackend(searcher=Mock(return_value=[PACKAGING]))
    pipeline = DocumentRetrievalPipeline(llm, backend=backend)
    result = await pipeline.retrieve_missing(QUESTION, ["packaging", "PACKAGING", "delivery", "refund", "other"])
    assert result[0]["chunk_id"] == "packaging"
    assert [c.args for c in backend.searcher.call_args_list] == [
        ("packaging", 2), ("delivery", 2), ("refund", 2),
    ]
    llm.chat.assert_not_awaited()


@pytest.mark.asyncio
async def test_correction_only_missing_deduplicates_rechecks_and_generates(monkeypatch):
    monkeypatch.setattr(settings, "DOCUMENT_RAG_USE_EVIDENCE_EVALUATOR", True)
    retrieval = mocked_retrieval([RETURN], [RETURN, PACKAGING])
    generator = Mock(chat=AsyncMock(return_value="7 days [S1]; packaging required [S2]."))
    judge = Mock(chat=AsyncMock(side_effect=[
        assessment("partial", ["packaging", "PACKAGING", QUESTION]),
        assessment("sufficient"),
    ]))
    result = await DocumentRAGService(generator, retrieval, judge_llm=judge).chat(QUESTION)
    retrieval.retrieve_missing.assert_awaited_once_with(QUESTION, ["packaging"])
    assert [s.section for s in result.sources] == ["Return Eligibility", "Packaging Requirements"]
    assert result.diagnostics.correction_queries == ["packaging"]
    assert result.diagnostics.evidence_status == "sufficient"
    assert judge.chat.await_count == 2
    generator.chat.assert_awaited_once()
    assert result.answer.startswith("7 days")


@pytest.mark.asyncio
async def test_correction_still_insufficient_abstains_without_second_retry(monkeypatch):
    monkeypatch.setattr(settings, "DOCUMENT_RAG_USE_EVIDENCE_EVALUATOR", True)
    retrieval = mocked_retrieval([RETURN])
    generator = Mock(chat=AsyncMock())
    judge = Mock(chat=AsyncMock(side_effect=[assessment("insufficient", ["international shipping"]),
                                            assessment("insufficient", ["one more query"])]))
    result = await DocumentRAGService(generator, retrieval, judge_llm=judge).chat(QUESTION)
    assert result.answer == INSUFFICIENT_INFORMATION
    assert result.diagnostics.outcome == "insufficient_evidence"
    assert result.diagnostics.evidence_status == "insufficient"
    retrieval.retrieve_missing.assert_awaited_once()
    generator.chat.assert_not_awaited()


@pytest.mark.asyncio
async def test_partial_evidence_preserves_supported_context(monkeypatch):
    monkeypatch.setattr(settings, "DOCUMENT_RAG_USE_EVIDENCE_EVALUATOR", True)
    retrieval = mocked_retrieval([RETURN])
    generator = Mock(chat=AsyncMock(return_value="7 days [S1]. Packaging is not specified by this evidence."))
    judge = Mock(chat=AsyncMock(return_value=assessment("partial", [])))
    result = await DocumentRAGService(generator, retrieval, judge_llm=judge).chat(QUESTION)
    context = json.loads(generator.chat.await_args.args[0][-1]["content"])
    assert context["evidence_status"].startswith("partial")
    assert result.diagnostics.evidence_status == "partial"
    assert result.answer.startswith("7 days")
    retrieval.retrieve_missing.assert_not_awaited()


@pytest.mark.asyncio
async def test_malformed_judge_fails_closed(monkeypatch):
    monkeypatch.setattr(settings, "DOCUMENT_RAG_USE_EVIDENCE_EVALUATOR", True)
    gen = Mock(chat=AsyncMock())
    judge = Mock(chat=AsyncMock(return_value=assessment("sufficient", ["contradictory extra query"])))
    result = await DocumentRAGService(gen, mocked_retrieval([RETURN]), judge_llm=judge).chat(QUESTION)
    assert result.answer == INSUFFICIENT_INFORMATION
    assert result.diagnostics.evidence_status == "error"
    gen.chat.assert_not_awaited()


@pytest.mark.asyncio
async def test_verification_regenerates_once_with_feedback_without_new_search(monkeypatch):
    monkeypatch.setattr(settings, "DOCUMENT_RAG_USE_ANSWER_VERIFIER", True)
    retrieval = mocked_retrieval([RETURN])
    gen = Mock(chat=AsyncMock(side_effect=["15 days [S1].", "7 days [S1]."]))
    judge = Mock(chat=AsyncMock(side_effect=[verification(passed=False), verification()]))
    result = await DocumentRAGService(gen, retrieval, judge_llm=judge).chat(QUESTION)
    assert result.answer == "7 days [S1]."
    assert result.diagnostics.verification_status == "passed"
    assert result.diagnostics.regeneration_attempts == 1
    payload = json.loads(gen.chat.await_args_list[-1].args[0][-1]["content"])
    assert payload["revision_feedback"] == ["Claim is not supported."]
    assert payload["question"] == QUESTION
    retrieval.retrieve.assert_awaited_once()
    retrieval.retrieve_missing.assert_not_awaited()
    assert judge.chat.await_count == 2


@pytest.mark.asyncio
async def test_two_failed_verifications_abstain(monkeypatch):
    monkeypatch.setattr(settings, "DOCUMENT_RAG_USE_ANSWER_VERIFIER", True)
    gen = Mock(chat=AsyncMock(return_value="15 days [S1]."))
    judge = Mock(chat=AsyncMock(return_value=verification(passed=False)))
    result = await DocumentRAGService(gen, mocked_retrieval([RETURN]), judge_llm=judge).chat(QUESTION)
    assert result.answer == INSUFFICIENT_INFORMATION
    assert result.diagnostics.outcome == "verification_failed"
    assert gen.chat.await_count == 2 and judge.chat.await_count == 2


@pytest.mark.asyncio
async def test_unknown_citation_rejected_even_without_judge():
    gen = Mock(chat=AsyncMock(return_value="7 days [S1] [S999]."))
    result = await DocumentRAGService(gen, mocked_retrieval([RETURN])).chat(QUESTION)
    assert result.answer == INSUFFICIENT_INFORMATION
    assert result.diagnostics.verification_status == "invalid_citations"
    gen.chat.assert_awaited_once()


@pytest.mark.asyncio
async def test_invalid_citation_regenerates_before_semantic_verifier(monkeypatch):
    monkeypatch.setattr(settings, "DOCUMENT_RAG_USE_ANSWER_VERIFIER", True)
    gen = Mock(chat=AsyncMock(side_effect=["15 days [S999]", "7 days [S1]."]))
    judge = Mock(chat=AsyncMock(return_value=verification()))
    result = await DocumentRAGService(gen, mocked_retrieval([RETURN]), judge_llm=judge).chat(QUESTION)
    assert result.answer == "7 days [S1]."
    assert result.diagnostics.regeneration_attempts == 1
    judge.chat.assert_awaited_once()


@pytest.mark.asyncio
async def test_verifier_timeout_abstains(monkeypatch):
    monkeypatch.setattr(settings, "DOCUMENT_RAG_USE_ANSWER_VERIFIER", True)
    gen = Mock(chat=AsyncMock(return_value="7 days [S1]."))
    judge = Mock(chat=AsyncMock(side_effect=httpx.ReadTimeout("mock timeout")))
    result = await DocumentRAGService(gen, mocked_retrieval([RETURN]), judge_llm=judge).chat(QUESTION)
    assert result.answer == INSUFFICIENT_INFORMATION
    assert result.diagnostics.verification_status == "error"


@pytest.mark.asyncio
async def test_no_evidence_no_judge_or_generation(monkeypatch):
    monkeypatch.setattr(settings, "DOCUMENT_RAG_USE_EVIDENCE_EVALUATOR", True)
    monkeypatch.setattr(settings, "DOCUMENT_RAG_USE_ANSWER_VERIFIER", True)
    gen = Mock(chat=AsyncMock())
    judge = Mock(chat=AsyncMock())
    result = await DocumentRAGService(gen, mocked_retrieval([]), judge_llm=judge).chat(QUESTION)
    assert result.answer == INSUFFICIENT_INFORMATION
    assert not result.sources
    gen.chat.assert_not_awaited()
    judge.chat.assert_not_awaited()


@pytest.mark.parametrize("answer,error", [
    ("7 days [S1, S2].", False), ("7 days [S1]. [S3]", True), ("7 days [s1].", True),
    ("7 days [S1; S2].", True), ("7 days [S1] [S999", True), ("7 days.", True), (INSUFFICIENT_INFORMATION, False),
])
def test_citation_format(answer, error):
    assert bool(citation_error(answer, {"S1", "S2"})) == error


def test_evidence_schema_bounds():
    with pytest.raises(ValidationError):
        EvidenceAssessment(status="partial", missing_queries=["a", "b", "c", "d"])
    with pytest.raises(ValidationError):
        EvidenceAssessment(status="sufficient", missing_queries=["a"])


def test_judge_model_is_configurable(monkeypatch):
    monkeypatch.setattr(settings, "DOCUMENT_RAG_USE_EVIDENCE_EVALUATOR", True)
    monkeypatch.setattr(settings, "DOCUMENT_RAG_USE_ANSWER_VERIFIER", True)
    monkeypatch.setattr(settings, "JUDGE_MODEL", "another-test-model")
    service = DocumentRAGService(llm=Mock(), retrieval=mocked_retrieval([]))
    assert isinstance(service.answer_verifier.llm, OllamaClient)
    assert service.answer_verifier.llm.model == "another-test-model"
    assert service.answer_verifier.llm is service.evidence_evaluator.llm


def test_metric_separation_and_abstention():
    data = GenerationJudgment(
        claims=[
            {"claim": "15 days", "supported_by_context": True, "has_citation": True, "citation_supports_claim": True},
            {"claim": "free", "supported_by_context": False, "has_citation": False, "citation_supports_claim": False},
        ],
        correct=False, relevant=True, complete=False, abstained=False, acknowledges_missing=False,
    )
    metrics = generation_metrics(data, "full")
    assert metrics["faithfulness"] == 0.5 and metrics["correctness"] == 0
    assert metrics["citation_correctness"] == 1 and metrics["citation_completeness"] == 0.5
    assert retrieval_metrics([RETURN, REFUND], [RETURN, PACKAGING]) == {
        "context_precision": 0.5, "context_recall": 0.5,
    }
    assert retrieval_metrics([RETURN], [])["context_recall"] is None
    abstention = data.model_copy(update={"claims": [], "abstained": True})
    assert generation_metrics(abstention, "none")["appropriate_abstention"] == 1
    assert generation_metrics(abstention, "none")["faithfulness"] is None


def test_dataset_gold_sections_exist():
    from app.ai.ingestion.chunker import chunk_document
    root = Path(__file__).resolve().parents[1]
    keys = set()
    for path in (root / "knowledge_base").glob("*.md"):
        keys.update((c["source"], c["section"]) for c in chunk_document(path.read_text(encoding="utf-8"), path.name))
    rows = json.loads((root / "evaluation/document_rag_eval_data.json").read_text(encoding="utf-8"))
    assert len({row["id"] for row in rows}) == len(rows)
    assert {row["answerability"] for row in rows} == {"full", "partial", "none"}
    for row in rows:
        assert all((item["source"], item["section"]) in keys for item in row["expected_sources"])


@pytest.mark.asyncio
async def test_offline_judge_receives_real_evidence_not_hypothesis_or_scores():
    judge = Mock(chat=AsyncMock(return_value=json.dumps({
        "claims": [], "correct": False, "relevant": True, "complete": False,
        "abstained": True, "acknowledges_missing": True,
    })))
    result = {
        "answer": INSUFFICIENT_INFORMATION,
        "sources": [{**RETURN, "citation_id": "S1", "retrieval_query": HYPOTHETICAL}],
        "retrieval": {"search_queries": [HYPOTHETICAL]},
    }
    sample = {"question": QUESTION, "expected_answer": "Expected answer", "answerability": "full"}
    await judge_answer(sample, result, judge)
    data = json.loads(judge.chat.await_args.args[0][-1]["content"])
    assert HYPOTHETICAL not in json.dumps(data)
    assert data["evidence"] == [{key: result["sources"][0][key]
                                 for key in ("citation_id", "source", "section", "text")}]
    assert data["expected_answer"] == "Expected answer"
