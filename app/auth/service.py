# app/auth/service.py
import hashlib
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Tuple
from fastapi import HTTPException, status

from app.auth.repository import AbstractAuthRepository
from app.auth.entities import UserEntity, AddressEntity
from app.auth.schemas import UserCreate, AddressCreate
from app.auth.security import (
    hash_password,
    verify_password,
    create_access_token,
    create_refresh_token,
    verify_access_token,
)


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class AuthService:
    def __init__(self, repo: AbstractAuthRepository):
        self.repo = repo

    async def register_user(self, data: UserCreate) -> UserEntity:
        existing = await self.repo.get_user_by_email(data.email)
        if existing:
            raise HTTPException(status_code=400, detail="Email is already registered.")
        return await self.repo.create_user(data.email, hash_password(data.password))

    async def login(self, email: str, password: str, device_info: str = "Unknown Device") -> Tuple[str, str]:
        user = await self.repo.get_user_by_email(email)
        if not user or not verify_password(password, user.hashed_password):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Incorrect email or password",
                headers={"WWW-Authenticate": "Bearer"},
            )
        if not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Account is disabled.",
            )
        access_token = create_access_token(
            data={"sub": user.email}, expires_delta=timedelta(minutes=10)
        )
        refresh_expires = timedelta(days=7)
        refresh_token = create_refresh_token(
            data={"sub": user.email}, expires_delta=refresh_expires
        )
        await self.repo.save_refresh_token(
            user.id, _hash_token(refresh_token),
            datetime.now(timezone.utc) + refresh_expires,
            device_info=device_info,
        )
        return access_token, refresh_token


    async def refresh_access_token(self, refresh_token: str) -> str:
        if not refresh_token:
            raise HTTPException(status_code=401, detail="Refresh token missing.")
        db_token = await self.repo.get_valid_refresh_token(_hash_token(refresh_token))
        if not db_token:
            raise HTTPException(status_code=401, detail="Invalid or expired session.")
        user = await self.repo.get_user_by_id(db_token.user_id)
        if not user or not user.is_active:
            raise HTTPException(status_code=401, detail="User account is disabled.")
        return create_access_token(data={"sub": user.email}, expires_delta=timedelta(minutes=10))

    async def get_current_user(self, token: str) -> UserEntity:
        payload = verify_access_token(token)
        if not payload:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired token.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        user = await self.repo.get_user_by_email(payload.get("sub"))
        if not user or not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Account is disabled.",
            )
        return user

    async def add_address(self, user_id: int, data: AddressCreate) -> AddressEntity:
        entity = AddressEntity(
            user_id=user_id, full_name=data.full_name, phone_number=data.phone_number,
            street_address=data.street_address, city=data.city, state=data.state,
            postal_code=data.postal_code, country=data.country, is_default=data.is_default,
        )
        return await self.repo.add_address(entity)

    async def list_addresses(self, user_id: int) -> List[AddressEntity]:
        return await self.repo.list_addresses(user_id)

    async def logout(self, refresh_token: Optional[str]) -> Optional[str]:
        if not refresh_token:
            return None
        return await self.repo.revoke_refresh_token(_hash_token(refresh_token))

    async def logout_all_devices(self, user_id: int) -> None:
        await self.repo.revoke_all_user_tokens(user_id)

