"""Run from project root with python -m scripts.reindex_products."""
import asyncio

from sqlalchemy import select
from starlette.concurrency import run_in_threadpool
from app.ai.indexing.product_index import get_index, close_indexes
from app.catalog.models import Product
from app.core.database import async_session_factory


async def main():
    async with async_session_factory() as db:
        rows = (await db.execute(select(Product))).scalars().all()
        products = [
            {"id": p.id, "name": p.name, "description": p.description,
             "brand": p.brand, "attributes": p.attributes}
            for p in rows
        ]
    count = await run_in_threadpool(lambda: get_index().reconcile(products))
    print(f"Reconciled {count} products in the semantic index.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    finally:
        close_indexes()
