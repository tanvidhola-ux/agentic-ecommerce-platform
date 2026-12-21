# app/auth/repository.py
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import List, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.auth.models import User, UserAddress, UserRefreshToken
from app.auth.entities import UserEntity, AddressEntity, RefreshTokenEntity


class AbstractAuthRepository(ABC):
    @abstractmethod
    async def get_user_by_email(self, email: str) -> Optional[UserEntity]:
        pass

    @abstractmethod
    async def get_user_by_id(self, user_id: int) -> Optional[UserEntity]:
        pass

    @abstractmethod
    async def create_user(self, email: str, hashed_password: str) -> UserEntity:
        pass

    @abstractmethod
    async def save_refresh_token(self, user_id: int, token_hash: str, expires_at: datetime) -> RefreshTokenEntity:
        pass

    @abstractmethod
    async def get_valid_refresh_token(self, token_hash: str) -> Optional[RefreshTokenEntity]:
        pass

    @abstractmethod
    async def add_address(self, address: AddressEntity) -> AddressEntity:
        pass

    @abstractmethod
    async def list_addresses(self, user_id: int) -> List[AddressEntity]:
        pass

    @abstractmethod
    async def revoke_all_user_tokens(self, user_id: int) -> None:
        pass

    @abstractmethod
    async def save_refresh_token(
        self, user_id: int, token_hash: str, expires_at: datetime, device_info: str = "Unknown Device"
    ) -> RefreshTokenEntity:
        pass


class SQLAlchemyAuthRepository(AbstractAuthRepository):
    def __init__(self, db: AsyncSession):
        self.db = db

    def _to_user_entity(self, m: User) -> UserEntity:
        return UserEntity(
            id=m.id, email=m.email, hashed_password=m.hashed_password,
            is_active=m.is_active, is_admin=m.is_admin, created_at=m.created_at
        )

    def _to_address_entity(self, m: UserAddress) -> AddressEntity:
        return AddressEntity(
            id=m.id, user_id=m.user_id, full_name=m.full_name,
            phone_number=m.phone_number, street_address=m.street_address,
            city=m.city, state=m.state, postal_code=m.postal_code,
            country=m.country, is_default=m.is_default, created_at=m.created_at
        )

    def _to_token_entity(self, m: UserRefreshToken) -> RefreshTokenEntity:
            return RefreshTokenEntity(
                id=m.id, user_id=m.user_id, token_hash=m.token_hash,
                expires_at=m.expires_at, is_revoked=m.is_revoked,
                device_info=m.device_info, created_at=m.created_at
            )

    async def get_user_by_email(self, email: str) -> Optional[UserEntity]:
        result = await self.db.execute(select(User).where(User.email == email))
        m = result.scalars().first()
        return self._to_user_entity(m) if m else None

    async def get_user_by_id(self, user_id: int) -> Optional[UserEntity]:
        result = await self.db.execute(select(User).where(User.id == user_id))
        m = result.scalars().first()
        return self._to_user_entity(m) if m else None

    async def create_user(self, email: str, hashed_password: str) -> UserEntity:
        m = User(email=email, hashed_password=hashed_password)
        self.db.add(m)
        await self.db.commit()
        await self.db.refresh(m)
        return self._to_user_entity(m)

    async def save_refresh_token(
        self, user_id: int, token_hash: str, expires_at: datetime, device_info: str = "Unknown Device"
    ) -> RefreshTokenEntity:
        m = UserRefreshToken(
            user_id=user_id, token_hash=token_hash,
            expires_at=expires_at, device_info=device_info
        )
        self.db.add(m)
        await self.db.commit()
        await self.db.refresh(m)
        return self._to_token_entity(m)

    async def get_valid_refresh_token(self, token_hash: str) -> Optional[RefreshTokenEntity]:
        query = select(UserRefreshToken).where(
            UserRefreshToken.token_hash == token_hash,
            UserRefreshToken.is_revoked == False,
            UserRefreshToken.expires_at > datetime.now(timezone.utc),
        )
        result = await self.db.execute(query)
        m = result.scalars().first()
        return self._to_token_entity(m) if m else None

    async def add_address(self, address: AddressEntity) -> AddressEntity:
        if address.is_default:
            existing = await self.db.execute(select(UserAddress).where(UserAddress.user_id == address.user_id))
            for addr in existing.scalars().all():
                addr.is_default = False
        m = UserAddress(
            user_id=address.user_id, full_name=address.full_name,
            phone_number=address.phone_number, street_address=address.street_address,
            city=address.city, state=address.state, postal_code=address.postal_code,
            country=address.country, is_default=address.is_default,
        )
        self.db.add(m)
        await self.db.commit()
        await self.db.refresh(m)
        return self._to_address_entity(m)

    async def list_addresses(self, user_id: int) -> List[AddressEntity]:
        result = await self.db.execute(select(UserAddress).where(UserAddress.user_id == user_id))
        return [self._to_address_entity(m) for m in result.scalars().all()]
    async def get_default_address(self, user_id: int) -> Optional[AddressEntity]:
        result = await self.db.execute(
            select(UserAddress).where(UserAddress.user_id == user_id, UserAddress.is_default == True)
        )
        m = result.scalars().first()
        return self._to_address_entity(m) if m else None
    
    async def revoke_refresh_token(self, token_hash: str) -> Optional[str]:
        result = await self.db.execute(
            select(UserRefreshToken).where(UserRefreshToken.token_hash == token_hash)
        )
        m = result.scalars().first()
        if not m:
            return None
        m.is_revoked = True
        await self.db.commit()
        return m.device_info


    async def revoke_all_user_tokens(self, user_id: int) -> None:
        result = await self.db.execute(
            select(UserRefreshToken).where(
                UserRefreshToken.user_id == user_id,
                UserRefreshToken.is_revoked == False,
            )
        )
        for token in result.scalars().all():
            token.is_revoked = True
        await self.db.commit()
