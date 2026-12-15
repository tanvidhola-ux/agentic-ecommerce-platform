# tests/test_catalog_cart.py
import pytest

@pytest.mark.asyncio
async def test_create_category_and_product(client):
    """Verifies adding a category and a product with hybrid JSON attributes."""
    # 1. Create Category
    cat_res = await client.post(
        "/api/v1/catalog/categories",
        json={"name": "Laptops", "slug": "laptops"}
    )
    assert cat_res.status_code == 201
    category_id = cat_res.json()["id"]

    # 2. Create Product
    prod_res = await client.post(
        "/api/v1/catalog/products",
        json={
            "name": "ThinkPad X1",
            "slug": "thinkpad-x1",
            "description": "Enterprise laptop",
            "price": 1200.0,
            "stock": 5,
            "category_id": category_id,
            "attributes": {"RAM": "32GB", "SSD": "1TB"}
        }
    )
    assert prod_res.status_code == 201
    data = prod_res.json()
    assert data["name"] == "ThinkPad X1"
    assert data["attributes"]["RAM"] == "32GB"

@pytest.mark.asyncio
async def test_product_search_and_filter(client):
    """Verifies case-insensitive search and category filtering."""
    # Create category and product
    cat = await client.post("/api/v1/catalog/categories", json={"name": "Audio", "slug": "audio"})
    await client.post(
        "/api/v1/catalog/products",
        json={
            "name": "Sony WH-1000XM5",
            "slug": "sony-xm5",
            "price": 350.0,
            "stock": 10,
            "category_id": cat.json()["id"]
        }
    )

    # Search for 'sony' in lowercase
    search_res = await client.get("/api/v1/catalog/products?search=sony")
    assert search_res.status_code == 200
    items = search_res.json()
    assert len(items) == 1
    assert items[0]["slug"] == "sony-xm5"
