"""Common input and output contracts for document retrieval strategies."""
from abc import ABC, abstractmethod
from dataclasses import dataclass

from app.ai.schemas import DocumentRetrievalTrace, RetrievalStrategy as StrategyName


@dataclass(frozen=True)
class RetrievalPlan:
    strategy: StrategyName
    search_queries: tuple[str, ...]
    reason: str


@dataclass(frozen=True)
class RetrievalRequest:
    question: str
    plan: RetrievalPlan
    # The first search can be reused when a direct search triggers expansion.
    initial_candidates: list[dict] | None = None


@dataclass
class CandidateGroup:
    """Ranked candidates for one information requirement."""
    query: str
    candidates: list[dict]
    limit: int


@dataclass
class RetrievalResult:
    trace: DocumentRetrievalTrace
    groups: list[CandidateGroup]


class RetrievalStrategy(ABC):
    def __init__(self, backend, llm=None):
        # All registered strategies share the same constructor contract.
        self.backend = backend
        self.llm = llm

    @abstractmethod
    async def retrieve(self, request: RetrievalRequest) -> RetrievalResult:
        """Return candidates before final reranking and deduplication."""
