"""Grounded policy answers, optional evidence correction and answer verification."""
import json
import logging
from dataclasses import dataclass
from typing import TypedDict
from langgraph.graph import StateGraph, START, END
from langgraph.runtime import Runtime

import httpx
from pydantic import ValidationError

from app.ai.evaluation.answer_verifier import AnswerVerifier
from app.ai.evaluation.citations import INSUFFICIENT_INFORMATION, citation_error
from app.ai.evaluation.evidence_evaluator import EvidenceEvaluator
from app.ai.llm.client import OllamaClient
from app.ai.llm.prompts import DOCUMENT_RAG_PROMPT
from app.ai.retrieval.documents.pipeline import DocumentRetrievalPipeline
from app.ai.schemas import DocumentRAGDiagnostics, DocumentRAGResponse, DocumentSource, DocumentRetrievalTrace
from app.core.config import settings

logger = logging.getLogger(__name__)
JUDGE_ERRORS = (ValidationError, httpx.HTTPError, ValueError, KeyError, TypeError)


class DocumentRAGService:
    def __init__(self, llm=None, retrieval=None, *, judge_llm=None,
                 evidence_evaluator=None, answer_verifier=None):
        self.llm = llm if llm is not None else OllamaClient()
        self.retrieval = (
            retrieval if retrieval is not None else DocumentRetrievalPipeline(self.llm)
        )
        judge = judge_llm
        if judge is None:
            judge = (
                OllamaClient(model=settings.JUDGE_MODEL)
                if settings.JUDGE_MODEL and settings.JUDGE_MODEL != settings.OLLAMA_MODEL
                else self.llm
            )
        self.evidence_evaluator = evidence_evaluator
        if self.evidence_evaluator is None and settings.DOCUMENT_RAG_USE_EVIDENCE_EVALUATOR:
            self.evidence_evaluator = EvidenceEvaluator(judge)
        self.answer_verifier = answer_verifier
        if self.answer_verifier is None and settings.DOCUMENT_RAG_USE_ANSWER_VERIFIER:
            self.answer_verifier = AnswerVerifier(judge)

    @staticmethod
    def _sources(chunks):
        return [
            DocumentSource(
                citation_id=f"S{i}", source=chunk["source"], section=chunk["section"],
                text=chunk["text"], score=chunk["score"],
                reranker_score=chunk.get("reranker_score"), rrf_score=chunk.get("rrf_score"),
                retrieval_query=chunk.get("retrieval_query"),
            )
            for i, chunk in enumerate(chunks, start=1)
        ]

    @staticmethod
    def _context(sources):
        # Real text only: no diagnostic scores, retrieval queries or HyDE passage.
        return [
            source.model_dump(exclude={"score", "reranker_score", "rrf_score", "retrieval_query"})
            for source in sources
        ]

    @staticmethod
    def _merge(chunks, extra):
        by_id = {chunk["chunk_id"]: chunk for chunk in chunks}
        for chunk in extra:
            by_id.setdefault(chunk["chunk_id"], chunk)
        return list(by_id.values())

    @staticmethod
    def _missing_queries(question, trace, missing_queries):
        # Avoid repeating an exact search that has already been attempted.
        seen = {item.strip().casefold() for item in [question, *trace.search_queries]}
        result = []
        for query in missing_queries:
            key = query.strip().casefold()
            if key and key not in seen:
                result.append(query.strip())
                seen.add(key)
        return result[:3]

    async def _generate(self, question, context, *, partial=False, feedback=None):
        data = {"question": question, "context": context}
        if partial:
            data["evidence_status"] = "partial; answer supported parts and acknowledge gaps"
        if feedback is not None:
            # Feedback is untrusted review data, not a source of policy facts.
            data["revision_feedback"] = feedback
        return (await self.llm.chat([
            {"role": "system", "content": DOCUMENT_RAG_PROMPT},
            {"role": "user", "content": json.dumps(data, ensure_ascii=False)},
        ])).strip()

    async def chat(self, message):
        state = await DOCUMENT_GRAPH.ainvoke({"question": message}, context=DocumentContext(self))
        return DocumentRAGResponse(
            answer=state["answer"], sources=state["sources"], retrieval=state["trace"],
            diagnostics=state["diagnostics"],
        )


class DocumentState(TypedDict):
    question: str
    trace: DocumentRetrievalTrace
    chunks: list[dict]
    sources: list[DocumentSource]
    diagnostics: DocumentRAGDiagnostics
    correction_queries: list[str]
    feedback: list[str] | None
    answer: str
    done: bool


@dataclass
class DocumentContext:
    service: DocumentRAGService


async def retrieve_node(state: DocumentState, runtime: Runtime[DocumentContext]):
    svc = runtime.context.service
    trace, chunks = await svc.retrieval.retrieve(state["question"])
    logger.info("Document retrieval strategy=%s searches=%d", trace.strategy, len(trace.search_queries))
    diagnostics = DocumentRAGDiagnostics(
        evidence_status="disabled" if svc.evidence_evaluator is None else "not_run",
        verification_status="disabled" if svc.answer_verifier is None else "not_run",
    )
    update = {"trace": trace, "chunks": chunks, "sources": svc._sources(chunks),
              "diagnostics": diagnostics, "correction_queries": [], "feedback": None, "done": False}
    if not chunks:
        diagnostics.evidence_status = "insufficient" if svc.evidence_evaluator else "disabled"
        diagnostics.outcome = "insufficient_evidence"
        update.update(answer=INSUFFICIENT_INFORMATION, done=True)
    return update


def fail(state, diagnostics, outcome="verification_failed"):
    diagnostics.outcome = outcome
    return {"diagnostics": diagnostics, "answer": INSUFFICIENT_INFORMATION, "done": True}


async def evidence_node(state: DocumentState, runtime: Runtime[DocumentContext]):
    svc = runtime.context.service
    diagnostics = state["diagnostics"].model_copy(deep=True)
    if svc.evidence_evaluator is None:
        return {"correction_queries": []}
    try:
        assessment = await svc.evidence_evaluator.evaluate(state["question"], svc._context(state["sources"]))
        diagnostics.evidence_status = assessment.status
        # Only one corrective batch, even if the second assessment requests more.
        queries = []
        if assessment.status != "sufficient" and not diagnostics.correction_queries:
            queries = svc._missing_queries(state["question"], state["trace"], assessment.missing_queries)
        if queries:
            diagnostics.correction_queries = queries
        elif assessment.status == "insufficient":
            return fail(state, diagnostics, "insufficient_evidence")
        return {"diagnostics": diagnostics, "correction_queries": queries}
    except JUDGE_ERRORS:
        logger.warning("Evidence assessment failed; abstaining")
        diagnostics.evidence_status = "error"
        return fail(state, diagnostics)


async def correction_node(state: DocumentState, runtime: Runtime[DocumentContext]):
    svc = runtime.context.service
    try:
        extra = await svc.retrieval.retrieve_missing(state["question"], state["correction_queries"])
        chunks = svc._merge(state["chunks"], extra)
        return {"chunks": chunks, "sources": svc._sources(chunks), "correction_queries": []}
    except JUDGE_ERRORS:
        diagnostics = state["diagnostics"].model_copy(deep=True)
        diagnostics.evidence_status = "error"
        logger.warning("Evidence correction failed; abstaining")
        return fail(state, diagnostics)


async def generation_node(state: DocumentState, runtime: Runtime[DocumentContext]):
    svc = runtime.context.service
    diagnostics = state["diagnostics"].model_copy(deep=True)
    feedback = state["feedback"]
    if feedback is not None:
        diagnostics.regeneration_attempts += 1
    answer = await svc._generate(state["question"], svc._context(state["sources"]),
                                 partial=diagnostics.evidence_status == "partial", feedback=feedback)
    return {"answer": answer, "diagnostics": diagnostics}


async def verification_node(state: DocumentState, runtime: Runtime[DocumentContext]):
    svc = runtime.context.service
    diagnostics = state["diagnostics"].model_copy(deep=True)
    answer = state["answer"]
    problem = citation_error(answer, {s.citation_id for s in state["sources"]})
    if problem:
        diagnostics.verification_status = "invalid_citations"
        feedback = [problem]
    elif svc.answer_verifier is None:
        diagnostics.outcome = "insufficient_evidence" if answer == INSUFFICIENT_INFORMATION else "answered"
        return {"diagnostics": diagnostics, "done": True}
    else:
        try:
            assessment = await svc.answer_verifier.verify(
                state["question"], svc._context(state["sources"]), answer)
        except JUDGE_ERRORS:
            diagnostics.verification_status = "error"
            return fail(state, diagnostics)
        if assessment.passed:
            diagnostics.verification_status = "passed"
            diagnostics.outcome = "insufficient_evidence" if answer == INSUFFICIENT_INFORMATION else "answered"
            return {"diagnostics": diagnostics, "done": True}
        diagnostics.verification_status = "failed"
        feedback = assessment.issues or ["Review grounding, relevance, completeness and citation support."]
    if svc.answer_verifier is None or diagnostics.regeneration_attempts >= 1:
        return fail(state, diagnostics)
    return {"diagnostics": diagnostics, "feedback": feedback}


def build_document_graph():
    builder = StateGraph(DocumentState, context_schema=DocumentContext)
    for name, node in (("retrieve", retrieve_node), ("evidence", evidence_node),
                       ("correct", correction_node), ("generate", generation_node), ("verify", verification_node)):
        builder.add_node(name, node)
    builder.add_edge(START, "retrieve")
    builder.add_conditional_edges("retrieve", lambda s: END if s["done"] else "evidence",
                                  [END, "evidence"])
    builder.add_conditional_edges("evidence", lambda s: END if s["done"] else (
        "correct" if s["correction_queries"] else "generate"), [END, "correct", "generate"])
    builder.add_conditional_edges("correct", lambda s: END if s["done"] else "evidence", [END, "evidence"])
    builder.add_edge("generate", "verify")
    builder.add_conditional_edges("verify", lambda s: END if s["done"] else "generate", [END, "generate"])
    return builder.compile()


DOCUMENT_GRAPH = build_document_graph()
