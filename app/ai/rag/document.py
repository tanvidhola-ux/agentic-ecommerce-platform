"""Grounded policy answers, optional evidence correction and answer verification."""
import json
import logging

import httpx
from pydantic import ValidationError

from app.ai.evaluation.answer_verifier import AnswerVerifier
from app.ai.evaluation.citations import INSUFFICIENT_INFORMATION, citation_error
from app.ai.evaluation.evidence_evaluator import EvidenceEvaluator
from app.ai.llm.client import OllamaClient
from app.ai.llm.prompts import DOCUMENT_RAG_PROMPT
from app.ai.retrieval.documents.pipeline import DocumentRetrievalPipeline
from app.ai.schemas import DocumentRAGDiagnostics, DocumentRAGResponse, DocumentSource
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
        trace, chunks = await self.retrieval.retrieve(message)
        logger.info("Document retrieval strategy=%s searches=%d", trace.strategy, len(trace.search_queries))
        diagnostics = DocumentRAGDiagnostics(
            evidence_status="disabled" if self.evidence_evaluator is None else "not_run",
            verification_status="disabled" if self.answer_verifier is None else "not_run",
        )

        def response(answer, sources, outcome="answered"):
            diagnostics.outcome = outcome
            return DocumentRAGResponse(
                answer=answer, sources=sources, retrieval=trace, diagnostics=diagnostics,
            )

        sources = self._sources(chunks)
        if not sources:
            diagnostics.evidence_status = "insufficient" if self.evidence_evaluator else "disabled"
            return response(INSUFFICIENT_INFORMATION, [], "insufficient_evidence")

        if self.evidence_evaluator is not None:
            try:
                assessment = await self.evidence_evaluator.evaluate(message, self._context(sources))
                diagnostics.evidence_status = assessment.status

                if assessment.status != "sufficient":
                    queries = self._missing_queries(message, trace, assessment.missing_queries)
                    if queries:
                        diagnostics.correction_queries = queries
                        extra = await self.retrieval.retrieve_missing(message, queries)
                        chunks = self._merge(chunks, extra)
                        sources = self._sources(chunks)
                        assessment = await self.evidence_evaluator.evaluate(message, self._context(sources))
                        diagnostics.evidence_status = assessment.status

                if assessment.status == "insufficient":
                    return response(INSUFFICIENT_INFORMATION, sources, "insufficient_evidence")
            except JUDGE_ERRORS:
                logger.warning("Evidence assessment or correction failed; abstaining")
                diagnostics.evidence_status = "error"
                return response(INSUFFICIENT_INFORMATION, sources, "verification_failed")

        context = self._context(sources)
        allowed_ids = {source.citation_id for source in sources}
        partial = diagnostics.evidence_status == "partial"
        answer = await self._generate(message, context, partial=partial)

        # At most two total answer generations; no retrieval during regeneration.
        for attempt in range(2):
            problem = citation_error(answer, allowed_ids)
            if problem:
                diagnostics.verification_status = "invalid_citations"
                feedback = [problem]
            elif self.answer_verifier is None:
                outcome = "insufficient_evidence" if answer == INSUFFICIENT_INFORMATION else "answered"
                return response(answer, sources, outcome)
            else:
                try:
                    assessment = await self.answer_verifier.verify(message, context, answer)
                    print("Verification:", assessment.model_dump())
                except JUDGE_ERRORS:
                    logger.warning("Answer verification failed; abstaining")
                    diagnostics.verification_status = "error"
                    return response(INSUFFICIENT_INFORMATION, sources, "verification_failed")
                if assessment.passed:
                    diagnostics.verification_status = "passed"
                    outcome = "insufficient_evidence" if answer == INSUFFICIENT_INFORMATION else "answered"
                    return response(answer, sources, outcome)
                diagnostics.verification_status = "failed"
                feedback = assessment.issues or ["Review grounding, relevance, completeness and citation support."]

            if self.answer_verifier is None or attempt == 1:
                return response(INSUFFICIENT_INFORMATION, sources, "verification_failed")

            diagnostics.regeneration_attempts += 1
            answer = await self._generate(message, context, partial=partial, feedback=feedback)
            print("Attempt:", attempt + 1)
            print("Generated answer:", answer)

        raise AssertionError("Bounded verification loop exhausted unexpectedly")
