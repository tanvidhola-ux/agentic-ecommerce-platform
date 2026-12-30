"""Compose retrieval strategies, select one, and finalize evidence."""
from app.ai.retrieval.documents.backend import DocumentSearchBackend
from app.ai.retrieval.documents.base import RetrievalRequest
from app.ai.retrieval.documents.factory import RetrievalStrategyFactory
from app.ai.retrieval.documents.selector import RetrievalStrategySelector
from app.ai.schemas import DocumentRetrievalTrace
from app.core.config import settings


class DocumentRetrievalPipeline:
    def __init__(
        self, llm, *, backend=None, selector=None, registry=None
    ):
        self.backend = (
            backend if backend is not None
            else DocumentSearchBackend(
                use_reranker=settings.DOCUMENT_RAG_USE_RERANKER
            )
        )
        self.selector = (
            selector if selector is not None
            else RetrievalStrategySelector(
                llm,
                mode=settings.DOCUMENT_RAG_RETRIEVAL_MODE,
                use_decomposition=settings.DOCUMENT_RAG_USE_DECOMPOSITION,
                min_score=settings.DOCUMENT_RAG_MULTI_QUERY_MIN_SCORE,
            )
        )
        self.factory = RetrievalStrategyFactory(self.backend, llm, registry=registry)

    async def retrieve(self, question) -> tuple[DocumentRetrievalTrace, list[dict]]:
        plan = await self.selector.select(question)
        strategy = self.factory.create(plan.strategy)
        result = await strategy.retrieve(RetrievalRequest(question, plan))

        # One bounded escalation, using raw candidates instead of reranking twice.
        # Do not re-expand if multi-query itself fell back to direct.
        if plan.strategy == "direct":
            fallback = self.selector.fallback(question, result)
            if fallback is not None:
                strategy = self.factory.create(fallback.strategy)
                result = await strategy.retrieve(
                    RetrievalRequest(question, fallback, result.groups[0].candidates)
                )

        return result.trace, await self.backend.finalize(result.groups)
