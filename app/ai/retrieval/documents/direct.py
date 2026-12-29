"""Single dense search using the original question."""
from app.ai.retrieval.documents.backend import DocumentSearchBackend
from app.ai.retrieval.documents.base import (
    CandidateGroup, RetrievalRequest, RetrievalResult, RetrievalStrategy,
)
from app.ai.schemas import DocumentRetrievalTrace


class DirectRetrievalStrategy(RetrievalStrategy):
    def __init__(self, backend: DocumentSearchBackend):
        self.backend = backend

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
