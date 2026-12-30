"""Select a strategy using the LLM planner, configuration and optional fallback."""
import logging

from pydantic import ValidationError

from app.ai.query.decomposition import plan_document_query
from app.ai.retrieval.documents.base import RetrievalPlan, RetrievalResult

logger = logging.getLogger(__name__)


class RetrievalStrategySelector:
    def __init__(self, llm, *, mode, use_decomposition, min_score=None):
        self.llm = llm
        self.mode = mode
        self.use_decomposition = use_decomposition
        self.min_score = min_score

    async def select(self, question) -> RetrievalPlan:
        original = (question,)
        if self.mode == "direct":
            return RetrievalPlan("direct", original, "forced_direct")
        if self.mode == "hyde":
            return RetrievalPlan("hyde", original, "forced_hyde")
        if self.mode == "multi_query":
            return RetrievalPlan("multi_query", original, "forced_multi_query")
        try:
            strategy, queries = await plan_document_query(question, self.llm)
        except ValidationError:
            logger.warning("Invalid retrieval plan; using direct search")
            return RetrievalPlan("direct", original, "invalid_plan")

        if len(queries) > 1 and (
            self.mode == "decomposition" or self.use_decomposition
        ):
            return RetrievalPlan("decomposition", tuple(queries), "multiple_requirements")
        if self.mode == "auto" and strategy == "multi_query":
            return RetrievalPlan("multi_query", original, "alternative_wording")
        return RetrievalPlan("direct", original, "single_requirement_or_decomposition_disabled")

    def fallback(self, question, result: RetrievalResult) -> RetrievalPlan | None:
        """Only auto-mode direct searches can escalate to multi-query."""
        if self.mode != "auto" or result.trace.strategy != "direct":
            return None
        candidates = result.groups[0].candidates
        if not candidates:
            return RetrievalPlan("multi_query", (question,), "empty_initial_results")
        if self.min_score is not None and max(c["score"] for c in candidates) < self.min_score:
            return RetrievalPlan("multi_query", (question,), "low_initial_similarity")
        return None
