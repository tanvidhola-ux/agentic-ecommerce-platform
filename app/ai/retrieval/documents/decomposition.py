"""Independent retrieval for each information requirement in a plan."""
from app.ai.retrieval.documents.backend import DocumentSearchBackend
from app.ai.retrieval.documents.base import (
    CandidateGroup, RetrievalRequest, RetrievalResult, RetrievalStrategy,
)
from app.ai.schemas import DocumentRetrievalTrace


class DecompositionStrategy(RetrievalStrategy):
    def __init__(self, backend: DocumentSearchBackend):
        self.backend = backend

    async def retrieve(self, request: RetrievalRequest) -> RetrievalResult:
        groups = []
        for query in request.plan.search_queries:
            candidates = await self.backend.search(query, final_limit=2)
            groups.append(CandidateGroup(query, candidates, limit=2))

        # Do not fuse unrelated information requirements with RRF.
        return RetrievalResult(
            trace=DocumentRetrievalTrace(
                strategy="decomposition",
                search_queries=list(request.plan.search_queries),
                reason=request.plan.reason,
            ),
            groups=groups,
        )
