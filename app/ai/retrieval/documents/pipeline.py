"""Compose retrieval strategies, select one, and finalize evidence."""
from collections.abc import Mapping

from app.ai.retrieval.documents.backend import DocumentSearchBackend
from app.ai.retrieval.documents.base import RetrievalRequest, RetrievalStrategy, StrategyName
from app.ai.retrieval.documents.decomposition import DecompositionStrategy
from app.ai.retrieval.documents.direct import DirectRetrievalStrategy
from app.ai.retrieval.documents.multi_query import MultiQueryStrategy
from app.ai.retrieval.documents.selector import RetrievalStrategySelector
from app.ai.schemas import DocumentRetrievalTrace
from app.core.config import settings


class DocumentRetrievalPipeline:
    def __init__(
        self,
        selector: RetrievalStrategySelector,
        strategies: Mapping[StrategyName, RetrievalStrategy],
        backend: DocumentSearchBackend,
    ):
        self.selector = selector
        self.strategies = dict(strategies)
        self.backend = backend

    async def retrieve(self, question) -> tuple[DocumentRetrievalTrace, list[dict]]:
        plan = await self.selector.select(question)
        result = await self.strategies[plan.strategy].retrieve(
            RetrievalRequest(question, plan)
        )

        # One bounded escalation, using raw candidates instead of reranking twice.
        # Do not re-expand if multi-query itself fell back to direct.
        if plan.strategy == "direct":
            fallback = self.selector.fallback(question, result)
            if fallback is not None:
                result = await self.strategies[fallback.strategy].retrieve(
                    RetrievalRequest(question, fallback, result.groups[0].candidates)
                )

        return result.trace, await self.backend.finalize(result.groups)


def build_document_retrieval(llm) -> DocumentRetrievalPipeline:
    """Composition root: construct the registry and inject shared dependencies."""
    backend = DocumentSearchBackend(use_reranker=settings.DOCUMENT_RAG_USE_RERANKER)
    direct = DirectRetrievalStrategy(backend)
    strategies = {
        "direct": direct,
        "decomposition": DecompositionStrategy(backend),
        "multi_query": MultiQueryStrategy(backend, llm, direct),
    }
    selector = RetrievalStrategySelector(
        llm,
        mode=settings.DOCUMENT_RAG_RETRIEVAL_MODE,
        use_decomposition=settings.DOCUMENT_RAG_USE_DECOMPOSITION,
        min_score=settings.DOCUMENT_RAG_MULTI_QUERY_MIN_SCORE,
    )
    return DocumentRetrievalPipeline(selector, strategies, backend)
