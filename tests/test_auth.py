# tests/test_auth.py
import pytest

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
