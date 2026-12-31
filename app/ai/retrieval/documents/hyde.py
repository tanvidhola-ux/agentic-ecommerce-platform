"""Original-question and hypothetical-document retrieval; evidence stays real."""
import logging

import httpx
from pydantic import ValidationError

from app.ai.query.hyde import generate_hypothetical_document
from app.ai.ranking.fusion import fuse_document_rankings
from app.ai.retrieval.documents.base import (
    CandidateGroup, RetrievalRequest, RetrievalResult, RetrievalStrategy,
)
from app.ai.retrieval.documents.direct import fallback_to_direct
from app.ai.schemas import DocumentRetrievalTrace

logger = logging.getLogger(__name__)


class HyDERetrievalStrategy(RetrievalStrategy):
    async def retrieve(self, request: RetrievalRequest) -> RetrievalResult:
        question = request.question
        try:
            hypothetical = await generate_hypothetical_document(question, self.llm)
        except (ValidationError, httpx.HTTPError, ValueError, KeyError, TypeError):
            logger.warning("HyDE generation failed; using direct retrieval")
            return await fallback_to_direct(self.backend, self.llm, request, "invalid_hypothetical_document")

        if hypothetical.casefold().strip() == question.casefold().strip():
            return await fallback_to_direct(self.backend, self.llm, request, "no_distinct_hypothetical_document")

        original = request.initial_candidates
        if original is None:
            original = await self.backend.search(question, final_limit=3)
        expanded = await self.backend.search(hypothetical, final_limit=3)
        fused = fuse_document_rankings(
            [(question, original), (hypothetical, expanded)],
            self.backend.candidate_limit(3),
        )
        return RetrievalResult(
            trace=DocumentRetrievalTrace(
                strategy="hyde",
                search_queries=[question, hypothetical],
                reason=request.plan.reason,
            ),
            groups=[CandidateGroup(question, fused, limit=3)],
        )
