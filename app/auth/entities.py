# app/auth/entities.py
from dataclasses import dataclass
from datetime import datetime
from typing import Optional


@dataclass
class UserEntity:
    email: str
    hashed_password: str
    is_active: bool = True
    is_admin: bool = False
    id: Optional[int] = None
    created_at: Optional[datetime] = None


@dataclass
class AddressEntity:
    user_id: int
    full_name: str
    phone_number: str
    street_address: str
    city: str
    state: str
    postal_code: str
    country: str = "India"
    is_default: bool = False
    id: Optional[int] = None
    created_at: Optional[datetime] = None


@dataclass
class RefreshTokenEntity:
    user_id: int
    token_hash: str
    expires_at: datetime
    device_info: str = "Unknown Device"
    is_revoked: bool = False
    id: Optional[int] = None
    created_at: Optional[datetime] = None
