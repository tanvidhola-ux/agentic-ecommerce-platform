# index_and_test_search.py
import asyncio
from sqlalchemy.future import select
from app.core.database import async_session_factory
from app.catalog.models import Product
from app.ai.semantic_search import index_products, semantic_search_products

async def main():
    async with async_session_factory() as db:
        rows = (await db.execute(select(Product))).scalars().all()
        products = [
            {
                "id": p.id, "name": p.name, "slug": p.slug,
                "description": p.description, "price": p.price,
                "stock": p.stock, "brand": p.brand, "attributes": p.attributes,
            }
            for p in rows
        ]
    count = index_products(products)
    print(f"✅ Indexed {count} products into Qdrant!\n")

    for q in ["something to keep my coffee hot", "laptop for deep learning under 80000"]:
        print(f"🔎 Query: '{q}'")
        max_p = 80000.0 if "80000" in q else None
        for r in semantic_search_products(q, max_price=max_p, limit=3):
            print(f"   [{r['score']}] {r['name']} — ₹{r['price']}")
        print()

asyncio.run(main())
