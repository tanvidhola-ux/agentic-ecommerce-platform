# tests/test_auth.py
import pytest
from app.auth.models import User
from app.auth.security import create_access_token

@pytest.mark.asyncio
async def test_register_user_success(client):
    """Verifies successful user registration."""
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": "newuser@test.com", "password": "secure_password_123"}
    )
    assert response.status_code == 201
    data = response.json()
    assert data["email"] == "newuser@test.com"
    assert "id" in data
    assert "hashed_password" not in data  # Security check: Never leak password!

@pytest.mark.asyncio
async def test_register_duplicate_email_fails(client):
    """Verifies duplicate registration is rejected with 400 Bad Request."""
    # Register once
    await client.post(
        "/api/v1/auth/register",
        json={"email": "duplicate@test.com", "password": "password_123"}
    )
    # Register second time with same email
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": "duplicate@test.com", "password": "password_123"}
    )
    assert response.status_code == 400
    assert response.json()["detail"] == "Email is already registered."

@pytest.mark.asyncio
async def test_login_success(client):
    """Verifies that login returns a valid OAuth2 JWT Access Token."""
    # 1. Register user
    await client.post(
        "/api/v1/auth/register",
        json={"email": "loginuser@test.com", "password": "password_123"}
    )
    # 2. Login using OAuth2 form data
    response = await client.post(
        "/api/v1/auth/login",
        data={"username": "loginuser@test.com", "password": "password_123"}
    )
    assert response.status_code == 200
    data = response.json()
    assert "access_token" in data
    assert data["token_type"] == "bearer"


@pytest.mark.parametrize(
    ("method", "path", "request_options"),
    [
        ("GET", "/api/v1/orders/cart", {}),
        ("POST", "/api/v1/orders/cart/items", {"json": {"product_id": 1}}),
        ("PUT", "/api/v1/orders/cart/items/1", {"params": {"new_quantity": 1}}),
        ("DELETE", "/api/v1/orders/cart/items/1", {}),
        ("POST", "/api/v1/orders/checkout", {"json": {"address_id": 1}}),
        ("GET", "/api/v1/orders/history", {}),
        ("GET", "/api/v1/orders/history/ORD-UNKNOWN", {}),
        ("POST", "/api/v1/orders/history/ORD-UNKNOWN/cancel", {}),
        (
            "PATCH",
            "/api/v1/orders/admin/ORD-UNKNOWN/status",
            {"json": {"new_status": "Shipped"}},
        ),
    ],
)
@pytest.mark.asyncio
async def test_disabled_user_is_rejected_by_all_order_routes(
    client, db_session, method, path, request_options
):
    email = "disabled-orders@test.com"
    db_session.add(User(email=email, hashed_password="", is_active=False))
    await db_session.commit()
    token = create_access_token({"sub": email})

    response = await client.request(
        method,
        path,
        headers={"Authorization": f"Bearer {token}"},
        **request_options,
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "Account is disabled."
