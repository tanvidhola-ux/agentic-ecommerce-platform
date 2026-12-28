# tests/test_catalog_cart.py
import asyncio
import hashlib
import json
import pytest
from decimal import Decimal
from unittest.mock import AsyncMock
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.auth.models import User, UserAddress
from app.catalog.models import Category, Product
from app.catalog.repository import SQLAlchemyCatalogRepository
from app.core.database import Base
from app.orders.models import Cart, CartItem, CheckoutIdempotencyRecord, Order, OrderItem
from app.orders.repository import SQLAlchemyOrderRepository
from app.payments.factory import PaymentResult, PaymentGatewayFactory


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


async def _seed_cancellable_order(db_session, order_status="Processing"):
    user = User(id=1, email="cancel@test.com", hashed_password="test-hash")
    category = Category(name="Cancellation", slug="cancellation")
    product = Product(
        name="Cancellation product",
        slug="cancellation-product",
        price=Decimal("10.00"),
        stock=3,
        category=category,
    )
    order = Order(
        order_id="ORD-CANCEL-001",
        user=user,
        shipping_address="Test address",
        payment_method="stripe",
        payment_status="Paid",
        order_status=order_status,
        total_price=Decimal("20.00"),
        items=[OrderItem(product=product, quantity=2, price_at_purchase=Decimal("10.00"))],
    )
    db_session.add_all([user, category, product, order])
    await db_session.commit()
    return product.id


async def _seed_checkout_cart(db_session):
    user = User(id=1, email="user@test.com", hashed_password="test-hash")
    address = UserAddress(
        user=user,
        full_name="Test User",
        phone_number="1234567890",
        street_address="1 Test Street",
        city="Test City",
        state="Test State",
        postal_code="12345",
        country="India",
    )
    category = Category(name="Checkout", slug="checkout")
    product = Product(
        name="Checkout product",
        slug="checkout-product",
        price=Decimal("10.00"),
        stock=5,
        category=category,
    )
    cart = Cart(user=user)
    cart.items.append(CartItem(product=product, quantity=2))
    db_session.add_all([user, address, category, product, cart])
    await db_session.commit()
    return address.id, product.id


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
async def test_product_create_and_update_publish_saved_values(admin_client, monkeypatch):
    publish = AsyncMock()
    monkeypatch.setattr("app.catalog.service.event_bus.publish", publish)
    category = await admin_client.post(
        "/api/v1/catalog/categories",
        json={"name": "Events", "slug": "events"},
    )
    created = await admin_client.post(
        "/api/v1/catalog/products",
        json={
            "name": "Event product",
            "slug": "event-product",
            "description": "Original description",
            "brand": "Example",
            "price": 12.5,
            "stock": 2,
            "attributes": {"color": "blue"},
            "category_id": category.json()["id"],
        },
    )
    assert created.status_code == 201
    payload = {
        "id": created.json()["id"],
        "name": "Event product",
        "slug": "event-product",
        "description": "Original description",
        "price": Decimal("12.50"),
        "stock": 2,
        "brand": "Example",
        "attributes": {"color": "blue"},
    }
    publish.assert_awaited_once_with("product_upserted", payload)

    publish.reset_mock()
    updated = await admin_client.put(
        f"/api/v1/catalog/products/{payload['id']}",
        json={"stock": 7, "attributes": {"color": "green"}},
    )
    assert updated.status_code == 200
    publish.assert_awaited_once_with(
        "product_upserted", {**payload, "stock": 7, "attributes": {"color": "green"}}
    )

    publish.reset_mock()
    missing = await admin_client.put("/api/v1/catalog/products/-1", json={"stock": 1})
    assert missing.status_code == 404
    publish.assert_not_awaited()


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
async def test_checkout_rejects_empty_cart(user_client, db_session):
    db_session.add(User(id=1, email="empty-cart@test.com", hashed_password="test-hash"))
    await db_session.commit()

    response = await user_client.post(
        "/api/v1/orders/checkout",
        json={"address_id": 1},
        headers={"Idempotency-Key": "empty-cart-key"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Your shopping cart is empty."


@pytest.mark.asyncio
async def test_checkout_requires_idempotency_key(user_client):
    response = await user_client.post(
        "/api/v1/orders/checkout",
        json={"address_id": 1},
    )

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_checkout_retry_returns_same_order_without_recharging(user_client, db_session):
    address_id, product_id = await _seed_checkout_cart(db_session)
    headers = {"Idempotency-Key": "checkout-replay-key"}
    payload = {"address_id": address_id, "payment_method": "cod"}

    first = await user_client.post("/api/v1/orders/checkout", json=payload, headers=headers)
    retry = await user_client.post("/api/v1/orders/checkout", json=payload, headers=headers)

    assert first.status_code == retry.status_code == 201
    assert retry.json() == first.json()
    orders = await db_session.execute(
        select(Order).where(Order.user_id == 1, Order.idempotency_id == "checkout-replay-key")
    )
    assert len(orders.scalars().all()) == 1
    stock = await db_session.execute(select(Product.stock).where(Product.id == product_id))
    assert stock.scalar_one() == 3


@pytest.mark.asyncio
@pytest.mark.asyncio
async def test_checkout_rejects_reusing_key_with_different_parameters(user_client, db_session):
    address_id, _ = await _seed_checkout_cart(db_session)
    headers = {"Idempotency-Key": "checkout-mismatch-key"}
    first = await user_client.post(
        "/api/v1/orders/checkout",
        json={"address_id": address_id, "payment_method": "cod"},
        headers=headers,
    )
    retry = await user_client.post(
        "/api/v1/orders/checkout",
        json={"address_id": address_id, "payment_method": "stripe"},
        headers=headers,
    )

    assert first.status_code == 201
    assert retry.status_code == 409
    assert "different checkout parameters" in retry.json()["detail"]


@pytest.mark.asyncio
async def test_checkout_in_progress_duplicate_does_not_repeat_side_effects(
    user_client, db_session, monkeypatch
):
    from app.orders import service as order_service_module

    address_id, product_id = await _seed_checkout_cart(db_session)
    key = "checkout-in-progress-key"
    fingerprint_payload = json.dumps(
        {
            "address_id": address_id,
            "payment_method": "cod",
            "coupon_code": None,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    fingerprint = hashlib.sha256(fingerprint_payload.encode("utf-8")).hexdigest()
    repository = SQLAlchemyOrderRepository(db_session)
    owns_claim, _ = await repository.claim_checkout(1, key, fingerprint)
    monkeypatch.setattr(order_service_module, "CHECKOUT_REPLAY_POLL_INTERVAL", 0)

    response = await user_client.post(
        "/api/v1/orders/checkout",
        json={"address_id": address_id, "payment_method": "cod"},
        headers={"Idempotency-Key": key},
    )

    assert owns_claim is True
    assert response.status_code == 409
    assert response.headers["retry-after"] == "1"
    orders = await db_session.execute(select(Order).where(Order.user_id == 1))
    assert orders.scalars().all() == []
    stock = await db_session.execute(select(Product.stock).where(Product.id == product_id))
    assert stock.scalar_one() == 5


@pytest.mark.asyncio
async def test_checkout_claim_is_atomic_and_user_scoped(tmp_path):
    database_path = (tmp_path / "checkout-idempotency.db").as_posix()
    engine = create_async_engine(f"sqlite+aiosqlite:///{database_path}")
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with session_factory() as session:
            session.add_all(
                [
                    User(id=1, email="claim-one@test.com", hashed_password="test-hash"),
                    User(id=2, email="claim-two@test.com", hashed_password="test-hash"),
                ]
            )
            await session.commit()

        async def claim(user_id):
            async with session_factory() as session:
                repository = SQLAlchemyOrderRepository(session)
                return await repository.claim_checkout(user_id, "shared-key", "fingerprint")

        first_user_claims = await asyncio.gather(claim(1), claim(1))
        second_user_claim = await claim(2)

        assert sum(owns_claim for owns_claim, _ in first_user_claims) == 1
        assert second_user_claim[0] is True
        async with session_factory() as session:
            records = await session.execute(select(CheckoutIdempotencyRecord))
            assert len(records.scalars().all()) == 2
    finally:
        await engine.dispose()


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


@pytest.mark.asyncio
async def test_admin_cannot_cancel_order_through_status_update(admin_client, db_session):
    await _seed_order(db_session)
    endpoint = "/api/v1/orders/admin/ORD-TEST-001/status"

    response = await admin_client.patch(endpoint, json={"new_status": "Cancelled"})

    assert response.status_code == 403
    assert "requested by the customer" in response.json()["detail"]


@pytest.mark.asyncio
@pytest.mark.parametrize("order_status", ["Pending", "Processing"])
async def test_customer_can_cancel_processing_order_and_restock_once(
    user_client, db_session, monkeypatch, order_status
):
    product_id = await _seed_cancellable_order(db_session, order_status=order_status)
    gateway = PaymentGatewayFactory.get_gateway("stripe")
    refund_calls = []
    original_refund = gateway.refund

    async def record_refund(transaction_id, amount, idempotency_key=None):
        refund_calls.append(idempotency_key)
        return await original_refund(transaction_id, amount, idempotency_key)

    monkeypatch.setattr(PaymentGatewayFactory, "get_gateway", lambda _method: gateway)
    monkeypatch.setattr(gateway, "refund", record_refund)
    endpoint = "/api/v1/orders/history/ORD-CANCEL-001/cancel"
    response = await user_client.post(endpoint)
    retry = await user_client.post(endpoint)

    assert response.status_code == retry.status_code == 200
    assert response.json()["order_status"] == "Cancelled"
    assert response.json()["payment_status"] == "Refunded"
    assert len(refund_calls) == 1
    stock = await db_session.execute(select(Product.stock).where(Product.id == product_id))
    assert stock.scalar_one() == 5


@pytest.mark.asyncio
async def test_customer_cannot_cancel_shipped_order(user_client, db_session):
    await _seed_cancellable_order(db_session, order_status="Shipped")

    response = await user_client.post(
        "/api/v1/orders/history/ORD-CANCEL-001/cancel"
    )

    assert response.status_code == 400
    assert "Invalid transition" in response.json()["detail"]


@pytest.mark.asyncio
async def test_failed_refund_does_not_cancel_or_restock(user_client, db_session, monkeypatch):
    product_id = await _seed_cancellable_order(db_session)

    class FailedRefundGateway:
        async def refund(self, transaction_id, amount, idempotency_key=None):
            return PaymentResult(
                success=False,
                transaction_id="failed-refund",
                status="Failed",
                message="Refund unavailable",
            )

    monkeypatch.setattr(
        PaymentGatewayFactory, "get_gateway", lambda _method: FailedRefundGateway()
    )
    response = await user_client.post(
        "/api/v1/orders/history/ORD-CANCEL-001/cancel"
    )

    assert response.status_code == 502
    order = await db_session.execute(
        select(Order).where(Order.order_id == "ORD-CANCEL-001")
    )
    assert order.scalar_one().order_status == "Processing"
    stock = await db_session.execute(select(Product.stock).where(Product.id == product_id))
    assert stock.scalar_one() == 3
