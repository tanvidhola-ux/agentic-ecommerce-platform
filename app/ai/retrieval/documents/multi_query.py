"""Alternative phrasings of one question, followed by rank fusion."""
import logging

from pydantic import ValidationError

from app.ai.query.expansion import generate_query_variations
from app.ai.ranking.fusion import fuse_document_rankings
from app.ai.retrieval.documents.base import (
    CandidateGroup, RetrievalRequest, RetrievalResult, RetrievalStrategy,
)
from app.ai.retrieval.documents.direct import fallback_to_direct
from app.ai.schemas import DocumentRetrievalTrace

logger = logging.getLogger(__name__)


class MultiQueryStrategy(RetrievalStrategy):
    async def retrieve(self, request: RetrievalRequest) -> RetrievalResult:
        question = request.question
        try:
            queries = await generate_query_variations(question, self.llm)
        except ValidationError:
            logger.warning("Invalid query expansion; retaining the original search")
            return await fallback_to_direct(self.backend, self.llm, request, "invalid_query_expansion")

        if len(queries) == 1:
            return await fallback_to_direct(self.backend, self.llm, request, "no_distinct_variations")

        searches = []
        for i, query in enumerate(queries):
            if i == 0 and request.initial_candidates is not None:
                candidates = request.initial_candidates
            else:
                candidates = await self.backend.search(query, final_limit=3)
            searches.append((query, candidates))

        fused = fuse_document_rankings(searches, self.backend.candidate_limit(3))
        return RetrievalResult(
            trace=DocumentRetrievalTrace(
                strategy="multi_query", search_queries=queries, reason=request.plan.reason
            ),
            groups=[CandidateGroup(question, fused, limit=3)],
        )
