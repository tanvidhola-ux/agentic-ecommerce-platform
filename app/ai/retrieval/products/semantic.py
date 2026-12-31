from starlette.concurrency import run_in_threadpool
from app.ai.indexing import product_index
from app.ai.schemas import SemanticSearchRequest, SemanticSearchHit
from app.catalog.schemas import ProductOut
from app.catalog.service import CatalogService


class SemanticSearchService:
    def __init__(self, catalog: CatalogService, index=None):
        self.catalog = catalog
        self.index = index

    async def search(self, request: SemanticSearchRequest) -> list[SemanticSearchHit]:
        # SQL is authoritative for current catalog values, not the vector index.
        candidates = await self.catalog.list_products(
            category_slug=request.category_slug,
            brand=request.brand,
            min_price=request.min_price,
            max_price=request.max_price,
            in_stock_only=request.in_stock_only,
            attributes=request.attributes,
            limit=None,
        )
        by_id = {p.id: p for p in candidates if p.id is not None and p.is_available}
        if not by_id:
            return []

        def rank():
            index = self.index if self.index is not None else product_index.get_index()
            return index.search(
                request.query, list(by_id), request.limit, request.min_score
            )

        hits = await run_in_threadpool(rank)
        return [
            SemanticSearchHit(score=round(score, 4), **ProductOut.model_validate(by_id[pid]).model_dump())
            for pid, score in hits if pid in by_id
        ]
