from functools import lru_cache

from starlette.concurrency import run_in_threadpool

from app.core.config import settings

from app.ai.hybrid_search import HybridSearchService

from app.ai.schemas import (
    SemanticSearchRequest,
    RerankedSearchHit
)

from app.catalog.service import CatalogService


@lru_cache(maxsize=1)
def get_reranker_model():

    from sentence_transformers import CrossEncoder

    return CrossEncoder(settings.RERANKER_MODEL)


class RerankedSearchService:

    def __init__(self, catalog: CatalogService):
        self.hybrid_service = HybridSearchService(catalog)

    async def search(self, request: SemanticSearchRequest):

        candidate_limit = min(
            50,
            max(20, request.limit * 4)
        )

        candidate_request = request.model_copy(
            update={"limit": candidate_limit}
        )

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

        model = get_reranker_model()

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

def rerank_documents(query, chunks, limit=3):

    if not chunks:
        return []

    model = get_reranker_model()

    pairs = [
        (
            query,
            chunk["section"] + "\n" + chunk["text"]
        )
        for chunk in chunks
    ]

    scores = model.predict(
        pairs,
        batch_size=8
    )

    ranked = sorted(
        zip(chunks, scores),
        key=lambda item: float(item[1]),
        reverse=True
    )

    return [
        {
            **chunk,
            "reranker_score": float(score)
        }
        for chunk, score in ranked[:limit]
    ]