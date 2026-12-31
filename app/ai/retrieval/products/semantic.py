from starlette.concurrency import run_in_threadpool
from app.ai.indexing import product_index
from app.ai.retrieval.products.common import eligible_products
from app.ai.schemas import ProductSearchRequest, SemanticSearchHit
from app.catalog.schemas import ProductOut
from app.catalog.service import CatalogService


class SemanticSearchService:
    def __init__(self, catalog: CatalogService, index=None):
        self.catalog = catalog
        self.index = index

    async def search(
        self, request: ProductSearchRequest, *, min_score: float | None = None
    ) -> list[SemanticSearchHit]:
        by_id = await eligible_products(self.catalog, request)
        if not by_id:
            return []

        def rank():
            index = self.index if self.index is not None else product_index.get_index()
            return index.search(
                request.query, list(by_id), request.limit, min_score
            )

        hits = await run_in_threadpool(rank)
        return [
            SemanticSearchHit(score=round(score, 4), **ProductOut.model_validate(by_id[pid]).model_dump())
            for pid, score in hits if pid in by_id
        ]
