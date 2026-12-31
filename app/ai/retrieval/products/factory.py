"""Choose the same product retriever for both AI entry points."""
from app.ai.retrieval.products.hybrid import HybridSearchService
from app.ai.retrieval.products.reranked import RerankedSearchService
from app.catalog.service import CatalogService
from app.core.config import settings


def get_product_retriever(catalog: CatalogService):
    if settings.PRODUCT_RAG_USE_RERANKER:
        return RerankedSearchService(catalog)
    return HybridSearchService(catalog)
