"""Single dense search using the original question."""
from app.ai.retrieval.documents.base import (
    CandidateGroup, RetrievalPlan, RetrievalRequest, RetrievalResult, RetrievalStrategy,
)
from app.ai.schemas import DocumentRetrievalTrace


class DirectRetrievalStrategy(RetrievalStrategy):
    async def retrieve(self, request: RetrievalRequest) -> RetrievalResult:
        query = request.question
        candidates = request.initial_candidates
        if candidates is None:
            candidates = await self.backend.search(query, final_limit=3)
        return RetrievalResult(
            trace=DocumentRetrievalTrace(
                strategy="direct",
                search_queries=[query],
                reason=request.plan.reason,
            ),
            groups=[CandidateGroup(query, candidates, limit=3)],
        )


async def fallback_to_direct(backend, llm, request, reason):
    """Reuse the original candidates if expansion fails."""
    return await DirectRetrievalStrategy(backend, llm).retrieve(
        RetrievalRequest(
            question=request.question,
            plan=RetrievalPlan("direct", (request.question,), reason),
            initial_candidates=request.initial_candidates,
        )
    )
