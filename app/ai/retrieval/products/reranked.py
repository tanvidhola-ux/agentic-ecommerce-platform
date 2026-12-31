"""Product retrieval followed by cross-encoder ranking."""
from starlette.concurrency import run_in_threadpool
from app.ai.retrieval.products.hybrid import HybridSearchService
from app.ai.ranking import reranker
from app.ai.schemas import ProductSearchRequest, RerankedSearchHit
from app.catalog.service import CatalogService


class RerankedSearchService:

    def __init__(self, catalog: CatalogService):
        self.hybrid_service = HybridSearchService(catalog)

    async def search(self, request: ProductSearchRequest):

        candidate_limit = min(
            50,
            max(20, request.limit * 4)
        )

        # Keep the same filters and change only the bounded candidate limit.
        candidate_request = request.model_copy(update={"limit": candidate_limit})

        products = await self.hybrid_service.search(
            candidate_request
        )

        if not products:
            return []

        return await run_in_threadpool(
            self.rerank,
            request.query,
            products,
            request.limit
        )

    def rerank(self, query, products, limit):

        model = reranker.get_reranker_model()

        pairs = []

        for p in products:

            text = (
                f"{p.name}. "
                f"{p.description or ''}. "
                f"Brand: {p.brand or ''}. "
                f"Specifications: {p.attributes or {}}."
            )

            pairs.append((query, text))

        scores = model.predict(
            pairs,
            batch_size=8
        )

        ranked = sorted(
            enumerate(zip(products, scores), start=1),
            key=lambda item: float(item[1][1]),
            reverse=True
        )

        return [
            RerankedSearchHit(
                **product.model_dump(),
                hybrid_rank=original_rank,
                reranker_score=round(float(score), 6)
            )
            for original_rank, (product, score)
            in ranked[:limit]
        ]
