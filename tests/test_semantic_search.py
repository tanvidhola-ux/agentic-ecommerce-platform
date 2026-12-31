import pytest
from sqlalchemy import update

from app.ai.indexing.product_index import product_text
from app.catalog.models import Product


def test_product_text_is_stable_and_excludes_live_values():
    product = {"name": "Coffee flask", "brand": "Example",
               "description": None, "attributes": {"b": 1, "a": 2},
               "price": 100, "stock": 2}
    changed = {**product, "price": 200, "stock": 0, "attributes": {"a": 2, "b": 1}}
    assert product_text(product) == product_text(changed)
    assert "None" not in product_text(product)
    assert "200" not in product_text(changed)


async def create_product(client, category_id, name, slug, price, stock=5, available=True):
    res = await client.post("/api/v1/catalog/products", json={
        "name": name, "slug": slug, "price": price, "stock": stock,
        "category_id": category_id, "brand": "Example",
        "is_available": available,
    })
    assert res.status_code == 201, res.text
    return res.json()


@pytest.mark.asyncio
async def test_search_filters_use_live_sql_values(admin_client, db_session, test_semantic_index):
    category = await admin_client.post("/api/v1/catalog/categories", json={
        "name": "Drinkware", "slug": "drinkware",
    })
    cid = category.json()["id"]
    first = await create_product(admin_client, cid, "Coffee flask", "flask", 100)
    second = await create_product(admin_client, cid, "Coffee mug", "mug", 150)
    await create_product(admin_client, cid, "Coffee cup", "cup", 50, available=False)

    # Simulate checkout or a direct SQL change which does not touch the vector index.
    await db_session.execute(update(Product).where(Product.id == first["id"]).values(
        stock=0, price=300,
    ))
    await db_session.commit()

    res = await admin_client.get("/api/v1/catalog/semantic-search", params={
        "q": "coffee", "max_price": 200, "brand": "Example", "category_slug": "drinkware",
        "limit": 1,
    })
    assert res.status_code == 200, res.text
    assert [p["id"] for p in res.json()] == [second["id"]]
    assert res.json()[0]["price"] == 150
    assert res.json()[0]["stock"] == 5
    assert res.json()[0]["score"] == 1.0

    # No need to re-embed for live price changes.
    await db_session.execute(update(Product).where(Product.id == second["id"]).values(price=175))
    await db_session.commit()
    res = await admin_client.get("/api/v1/catalog/semantic-search", params={"q": "coffee"})
    assert res.json()[0]["price"] == 175


@pytest.mark.asyncio
async def test_product_events_index_changes_and_delete(admin_client, test_semantic_index):
    category = await admin_client.post("/api/v1/catalog/categories", json={
        "name": "Products", "slug": "products",
    })
    created = await create_product(admin_client, category.json()["id"], "Coffee mug", "mug", 20)
    pid = created["id"]
    assert test_semantic_index.client.count(test_semantic_index.collection).count == 1
    calls = test_semantic_index.model.calls

    # Stock and price only: vector does not change.
    res = await admin_client.put(f"/api/v1/catalog/products/{pid}", json={"price": 25, "stock": 4})
    assert res.status_code == 200
    assert test_semantic_index.model.calls == calls

    # New semantic content: re-embed.
    res = await admin_client.put(f"/api/v1/catalog/products/{pid}", json={"name": "Laptop"})
    assert res.status_code == 200
    assert test_semantic_index.model.calls == calls + 1
    hits = test_semantic_index.search("computer", [pid], 1, min_score=0.9)
    assert hits == [(pid, 1.0)]

    res = await admin_client.delete(f"/api/v1/catalog/products/{pid}")
    assert res.status_code == 204
    assert test_semantic_index.client.count(test_semantic_index.collection).count == 0


def test_reconcile_removes_orphans(test_semantic_index):
    test_semantic_index.upsert([{"id": 1, "name": "Coffee mug"}, {"id": 2, "name": "Laptop"}])
    assert test_semantic_index.reconcile([{"id": 2, "name": "Laptop"}]) == 1
    assert test_semantic_index.client.count(test_semantic_index.collection).count == 1
    assert test_semantic_index.reconcile([]) == 0
    assert test_semantic_index.client.count(test_semantic_index.collection).count == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("params", [
    {"q": " "}, {"q": "coffee", "limit": 0},
    {"q": "coffee", "max_price": -1},
    {"q": "coffee", "min_price": 100, "max_price": 50},
    {"q": "coffee", "limit": 51},
])
@pytest.mark.parametrize("path", ["semantic-search", "hybrid-search", "reranked-search"])
async def test_invalid_search_params(client, params, path):
    res = await client.get(f"/api/v1/catalog/{path}", params=params)
    assert res.status_code == 422


@pytest.mark.asyncio
async def test_index_failure_does_not_undo_catalog_write(admin_client, monkeypatch, test_semantic_index):
    def fail(*args, **kwargs):
        raise RuntimeError("index offline")

    monkeypatch.setattr(test_semantic_index, "upsert", fail)
    category = await admin_client.post("/api/v1/catalog/categories", json={
        "name": "Fallback", "slug": "fallback",
    })
    created = await create_product(admin_client, category.json()["id"], "Mug", "mug", 20)
    res = await admin_client.get("/api/v1/catalog/products/mug")
    assert res.status_code == 200
    assert res.json()["id"] == created["id"]


@pytest.mark.asyncio
async def test_search_returns_503_when_index_is_unavailable(admin_client, monkeypatch, test_semantic_index):
    category = await admin_client.post("/api/v1/catalog/categories", json={
        "name": "Products", "slug": "products",
    })
    await create_product(admin_client, category.json()["id"], "Coffee mug", "mug", 25)

    def fail(*args, **kwargs):
        raise RuntimeError("index offline")

    monkeypatch.setattr(test_semantic_index, "search", fail)
    res = await admin_client.get("/api/v1/catalog/semantic-search", params={"q": "coffee"})
    assert res.status_code == 503


@pytest.mark.asyncio
async def test_min_score_can_exclude_irrelevant_results(admin_client):
    category = await admin_client.post("/api/v1/catalog/categories", json={
        "name": "Products", "slug": "products",
    })
    await create_product(admin_client, category.json()["id"], "Laptop", "laptop", 100)
    res = await admin_client.get("/api/v1/catalog/semantic-search", params={
        "q": "coffee", "min_score": 0.8,
    })
    assert res.status_code == 200
    assert res.json() == []
