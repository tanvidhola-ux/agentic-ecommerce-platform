from collections import defaultdict
from starlette.concurrency import run_in_threadpool

from app.ai import semantic_search
from app.ai.keyword_search import keyword_search

from app.ai.schemas import (
    SemanticSearchRequest,
    HybridSearchHit
)

from app.catalog.schemas import ProductOut
from app.catalog.service import CatalogService


def reciprocal_rank_fusion(rankings, k=60):

    scores = defaultdict(float)

    for ranking in rankings:

        for rank, product_id in enumerate(
            ranking, start=1
        ):
            scores[product_id] += 1 / (k + rank)

    return sorted(
        scores.items(),
        key=lambda item: item[1],
        reverse=True
    )

class HybridSearchService:

    def __init__(self, catalog: CatalogService):
        self.catalog = catalog

    async def search(self, request: SemanticSearchRequest):

        # Step 1: Fetch eligible products
        products = await self.catalog.list_products(
            category_slug=request.category_slug,
            brand=request.brand,
            min_price=request.min_price,
            max_price=request.max_price,
            in_stock_only=request.in_stock_only,
            limit=None
        )

        # Step 2: Exclude unavailable products
        by_id = {
            p.id: p
            for p in products
            if p.id is not None and p.is_available
        }

        if not by_id:
            return []

        candidate_limit = min(
            len(by_id),
            max(20, request.limit * 4)
        )

        def retrieve_and_fuse():

            # Step 3: Semantic retrieval
            index = semantic_search.get_index()

            dense_hits = index.search(
                query=request.query,
                allowed_ids=list(by_id),
                limit=candidate_limit
            )

            semantic_ranking = [
                product_id
                for product_id, score in dense_hits
            ]

            # Step 4: Keyword retrieval
            keyword_ranking = keyword_search(
                query=request.query,
                products=list(by_id.values()),
                limit=candidate_limit
            )

            # Step 5: Combine rankings
            fused_results = reciprocal_rank_fusion([
                keyword_ranking,
                semantic_ranking
            ])

            return (
                fused_results,
                semantic_ranking,
                keyword_ranking
            )

        fused_results, semantic_ranking, keyword_ranking = (
            await run_in_threadpool(retrieve_and_fuse)
        )

        # Step 6: Map product IDs to ranking positions
        semantic_positions = {
            pid: rank
            for rank, pid in enumerate(
                semantic_ranking, start=1
            )
        }

        keyword_positions = {
            pid: rank
            for rank, pid in enumerate(
                keyword_ranking, start=1
            )
        }

        # Step 7: Return live product details
        return [
            HybridSearchHit(
                **ProductOut.model_validate(
                    by_id[pid]
                ).model_dump(),

                rrf_score=round(score, 6),

                semantic_rank=semantic_positions.get(pid),

                keyword_rank=keyword_positions.get(pid)
            )

            for pid, score in fused_results[:request.limit]
        ]