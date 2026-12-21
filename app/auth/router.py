# app/auth/router.py
from fastapi import APIRouter, Depends, Response, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from typing import List

from app.core.dependencies import get_auth_service, get_current_user
from app.core.config import settings
from app.auth.service import AuthService
from app.auth.entities import UserEntity
from app.auth.schemas import UserCreate, UserOut, AddressCreate, AddressOut

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def register_user(
    user_data: UserCreate,
    service: AuthService = Depends(get_auth_service),
):
    return await service.register_user(user_data)


@router.post("/login")
async def login_for_access_token(
    request: Request,
    response: Response,
    form_data: OAuth2PasswordRequestForm = Depends(),
    service: AuthService = Depends(get_auth_service),
):
    device_info=request.headers.get("user-agent", "Unknown Device")
    access_token, refresh_token = await service.login(form_data.username, form_data.password, device_info)
    response.set_cookie(
        key="refresh_token",
        value=refresh_token,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite="lax",
        max_age=7 * 24 * 60 * 60,
        path="/api/v1/auth",
    )
    return {"access_token": access_token, "token_type": "bearer", "expires_in": 600}


@router.post("/refresh")
async def refresh_access_token(
    request: Request,
    service: AuthService = Depends(get_auth_service),
):
    new_access_token = await service.refresh_access_token(request.cookies.get("refresh_token"))
    return {"access_token": new_access_token, "token_type": "bearer", "expires_in": 600}


@router.get("/me", response_model=UserOut)
async def get_me(user: UserEntity = Depends(get_current_user)):
    return user


@router.post("/addresses", response_model=AddressOut, status_code=status.HTTP_201_CREATED)
async def add_shipping_address(
    address_data: AddressCreate,
    user: UserEntity = Depends(get_current_user),
    service: AuthService = Depends(get_auth_service),
):
    return await service.add_address(user.id, address_data)


@router.get("/addresses", response_model=List[AddressOut])
async def list_shipping_addresses(
    user: UserEntity = Depends(get_current_user),
    service: AuthService = Depends(get_auth_service),
):
    return await service.list_addresses(user.id)

@router.post("/logout")
async def logout_current_device(
    request: Request,
    response: Response,
    service: AuthService = Depends(get_auth_service),
):
    device = await service.logout(request.cookies.get("refresh_token"))
    response.delete_cookie(
        key="refresh_token",
        secure=settings.COOKIE_SECURE,
        path="/api/v1/auth",
    )
    return {
        "message": "Logged out of current device successfully.",
        "device": device or "Unknown Device",
    }

@router.post("/logout/all")
async def logout_all_devices(
    user: UserEntity = Depends(get_current_user),
    service: AuthService = Depends(get_auth_service),
):
    await service.logout_all_devices(user.id)
    return {"message": "Logged out of all devices successfully."}
