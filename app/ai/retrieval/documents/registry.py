"""Maps supported strategy names to classes, not initialized objects."""
from app.ai.retrieval.documents.base import RetrievalStrategy, StrategyName
from app.ai.retrieval.documents.direct import DirectRetrievalStrategy
from app.ai.retrieval.documents.decomposition import DecompositionStrategy
from app.ai.retrieval.documents.multi_query import MultiQueryStrategy
from app.ai.retrieval.documents.hyde import HyDERetrievalStrategy


STRATEGY_REGISTRY: dict[StrategyName, type[RetrievalStrategy]] = {
    "direct": DirectRetrievalStrategy,
    "decomposition": DecompositionStrategy,
    "multi_query": MultiQueryStrategy,
    "hyde": HyDERetrievalStrategy,
}
