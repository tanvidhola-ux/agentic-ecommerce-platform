"""Instantiate only the requested strategy using the class registry."""
from collections.abc import Mapping

from app.ai.retrieval.documents.base import RetrievalStrategy, StrategyName
from app.ai.retrieval.documents.registry import STRATEGY_REGISTRY


class RetrievalStrategyFactory:
    def __init__(
        self,
        backend,
        llm,
        registry: Mapping[StrategyName, type[RetrievalStrategy]] | None = None,
    ):
        self.backend = backend
        self.llm = llm
        self.registry = STRATEGY_REGISTRY if registry is None else registry

    def create(self, strategy_name: StrategyName) -> RetrievalStrategy:
        strategy_class = self.registry[strategy_name]
        return strategy_class(backend=self.backend, llm=self.llm)
