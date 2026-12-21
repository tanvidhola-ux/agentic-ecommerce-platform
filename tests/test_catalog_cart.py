# tests/test_catalog_cart.py
import pytest
from decimal import Decimal
from sqlalchemy import select

from app.auth.models import User
from app.catalog.models import Category, Product
from app.catalog.repository import SQLAlchemyCatalogRepository
from app.orders.models import Cart, CartItem, Order


async def _seed_order(db_session, order_status="Processing"):
    user = User(email="order@test.com", hashed_password="test-hash")
    order = Order(
        order_id="ORD-TEST-001",
        user=user,
        shipping_address="Test address",
        payment_method="cod",
        payment_status="Pending",
        order_status=order_status,
        total_price=Decimal("20.00"),
    )
    db_session.add(order)
    await db_session.commit()
    return order

@pytest.mark.asyncio
async def test_create_category_and_product(admin_client):
    """Verifies adding a category and a product with hybrid JSON attributes."""
    # 1. Create Category
    cat_res = await admin_client.post(
        "/api/v1/catalog/categories",
        json={"name": "Laptops", "slug": "laptops"}
    )
    assert cat_res.status_code == 201
    category_id = cat_res.json()["id"]

    # 2. Create Product
    prod_res = await admin_client.post(
        "/api/v1/catalog/products",
        json={
            "name": "ThinkPad X1",
            "slug": "thinkpad-x1",
            "description": "Enterprise laptop",
            "brand": "Lenovo",
            "image_url": "https://example.com/thinkpad-x1.jpg",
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
    assert data["brand"] == "Lenovo"
    assert data["image_url"] == "https://example.com/thinkpad-x1.jpg"

    detail_res = await admin_client.get("/api/v1/catalog/products/thinkpad-x1")
    assert detail_res.status_code == 200
    assert detail_res.json()["brand"] == "Lenovo"
    assert detail_res.json()["image_url"] == "https://example.com/thinkpad-x1.jpg"

@pytest.mark.asyncio
async def test_product_search_and_filter(admin_client):
    """Verifies case-insensitive search and category filtering."""
    # Create category and product
    cat = await admin_client.post("/api/v1/catalog/categories", json={"name": "Audio", "slug": "audio"})
    await admin_client.post(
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
    search_res = await admin_client.get("/api/v1/catalog/products?search=sony")
    assert search_res.status_code == 200
    items = search_res.json()
    assert len(items) == 1
    assert items[0]["slug"] == "sony-xm5"


@pytest.mark.asyncio
async def test_product_advanced_filters_are_applied_before_pagination(admin_client):
    category = await admin_client.post(
        "/api/v1/catalog/categories",
        json={"name": "Filter Items", "slug": "filter-items"},
    )
    category_id = category.json()["id"]
    products = [
        {
            "name": "Acme Black One",
            "slug": "acme-black-one",
            "brand": "Acme",
            "price": 20,
            "stock": 3,
            "category_id": category_id,
            "attributes": {"color": "Black"},
        },
        {
            "name": "Acme Black Two",
            "slug": "acme-black-two",
            "brand": "Acme",
            "price": 25,
            "stock": 2,
            "category_id": category_id,
            "attributes": {"color": "Black"},
        },
        {
            "name": "Acme Sold Out",
            "slug": "acme-sold-out",
            "brand": "Acme",
            "price": 22,
            "stock": 0,
            "category_id": category_id,
            "attributes": {"color": "Black"},
        },
        {
            "name": "Other White",
            "slug": "other-white",
            "brand": "Other",
            "price": 24,
            "stock": 2,
            "category_id": category_id,
            "attributes": {"color": "White"},
        },
    ]
    for product in products:
        response = await admin_client.post("/api/v1/catalog/products", json=product)
        assert response.status_code == 201

    response = await admin_client.get(
        "/api/v1/catalog/products",
        params={
            "brand": "ACME",
            "min_price": 20,
            "max_price": 25,
            "in_stock_only": "true",
            "attr_key": "color",
            "attr_value": "black",
            "sort": "price_desc",
            "page": 2,
            "limit": 1,
        },
    )

    assert response.status_code == 200
    assert [product["slug"] for product in response.json()] == ["acme-black-one"]


@pytest.mark.asyncio
async def test_repository_updates_and_deletes_products(db_session):
    category = Category(name="Repository", slug="repository")
    product = Product(
        name="Repository product",
        slug="repository-product",
        price=Decimal("19.99"),
        stock=1,
        category=category,
    )
    db_session.add(product)
    await db_session.commit()

    repository = SQLAlchemyCatalogRepository(db_session)
    updated = await repository.update_product(
        product.id,
        {"brand": "Updated brand", "stock": 5},
    )

    assert updated is not None
    assert updated.brand == "Updated brand"
    assert updated.stock == 5
    assert await repository.update_product(-1, {"stock": 2}) is None
    assert await repository.delete_product(product.id) is True
    assert await repository.get_product_by_id(product.id) is None
    assert await repository.delete_product(product.id) is False


@pytest.mark.asyncio
async def test_admin_can_partially_update_product(admin_client):
    category = await admin_client.post(
        "/api/v1/catalog/categories",
        json={"name": "Update Items", "slug": "update-items"},
    )
    created = await admin_client.post(
        "/api/v1/catalog/products",
        json={
            "name": "Update target",
            "slug": "update-target",
            "brand": "Original brand",
            "price": 12.5,
            "stock": 2,
            "category_id": category.json()["id"],
        },
    )

    response = await admin_client.put(
        f"/api/v1/catalog/products/{created.json()['id']}",
        json={"stock": 7},
    )

    assert response.status_code == 200
    assert response.json()["stock"] == 7
    assert response.json()["brand"] == "Original brand"
    assert response.json()["name"] == "Update target"


@pytest.mark.asyncio
async def test_admin_can_delete_product(admin_client):
    category = await admin_client.post(
        "/api/v1/catalog/categories",
        json={"name": "Delete Items", "slug": "delete-items"},
    )
    created = await admin_client.post(
        "/api/v1/catalog/products",
        json={
            "name": "Delete target",
            "slug": "delete-target",
            "price": 12.5,
            "stock": 2,
            "category_id": category.json()["id"],
        },
    )

    response = await admin_client.delete(
        f"/api/v1/catalog/products/{created.json()['id']}"
    )

    assert response.status_code == 204
    detail_response = await admin_client.get("/api/v1/catalog/products/delete-target")
    assert detail_response.status_code == 404


@pytest.mark.asyncio
async def test_product_mutations_require_admin(user_client):
    update_response = await user_client.put(
        "/api/v1/catalog/products/1",
        json={"stock": 10},
    )
    delete_response = await user_client.delete("/api/v1/catalog/products/1")

    assert update_response.status_code == 403
    assert delete_response.status_code == 403


@pytest.mark.asyncio
async def test_product_mutations_return_404_for_missing_products(admin_client):
    update_response = await admin_client.put(
        "/api/v1/catalog/products/99999",
        json={"stock": 10},
    )
    delete_response = await admin_client.delete("/api/v1/catalog/products/99999")

    assert update_response.status_code == 404
    assert delete_response.status_code == 404


@pytest.mark.asyncio
async def test_checkout_preview_returns_cart_totals(user_client, db_session):
    user = User(email="preview@test.com", hashed_password="test-hash")
    category = Category(name="Preview", slug="preview")
    product = Product(
        name="Preview product",
        slug="preview-product",
        price=Decimal("10.25"),
        stock=5,
        category=category,
    )
    cart = Cart(user=user)
    cart.items.append(CartItem(product=product, quantity=2))
    db_session.add(cart)
    await db_session.commit()

    response = await user_client.post("/api/v1/orders/checkout/preview")

    assert response.status_code == 200
    assert response.json() == {
        "subtotal": 20.5,
        "discount_code": None,
        "discount_amount": 0.0,
        "final_total": 20.5,
        "items_count": 2,
    }


@pytest.mark.asyncio
async def test_checkout_preview_rejects_empty_cart(user_client, db_session):
    db_session.add(User(id=1, email="empty-cart@test.com", hashed_password="test-hash"))
    await db_session.commit()

    response = await user_client.post("/api/v1/orders/checkout/preview")

    assert response.status_code == 400
    assert response.json()["detail"] == "Your shopping cart is empty."


@pytest.mark.asyncio
async def test_order_status_update_requires_admin(user_client):
    response = await user_client.patch(
        "/api/v1/orders/admin/ORD-TEST-001/status",
        json={"new_status": "Shipped"},
    )

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_admin_can_advance_order_status(admin_client, db_session):
    await _seed_order(db_session)

    response = await admin_client.patch(
        "/api/v1/orders/admin/ORD-TEST-001/status",
        json={"new_status": "Shipped"},
    )

    assert response.status_code == 200
    assert response.json()["order_id"] == "ORD-TEST-001"
    assert response.json()["order_status"] == "Shipped"


@pytest.mark.asyncio
async def test_admin_cannot_skip_order_status_transition(admin_client, db_session):
    await _seed_order(db_session)

    response = await admin_client.patch(
        "/api/v1/orders/admin/ORD-TEST-001/status",
        json={"new_status": "Delivered"},
    )

    assert response.status_code == 400
    assert "Invalid transition" in response.json()["detail"]
