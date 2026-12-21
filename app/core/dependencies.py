# app/core/dependencies.py
from fastapi import Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi.security import OAuth2PasswordBearer
from app.core.config import settings
from app.auth.service import AuthService
from app.auth.repository import SQLAlchemyAuthRepository
from app.auth.entities import UserEntity

oauth2_scheme = OAuth2PasswordBearer(tokenUrl=f"{settings.API_V1_STR}/auth/login")

from app.core.database import get_db_session
from app.catalog.repository import SQLAlchemyCatalogRepository
from app.catalog.service import CatalogService
from app.discounts.repository import SQLAlchemyDiscountRepository
from app.discounts.service import DiscountService
from app.orders.repository import SQLAlchemyOrderRepository
from app.orders.service import OrderService


def get_catalog_service(db: AsyncSession = Depends(get_db_session)) -> CatalogService:
    return CatalogService(SQLAlchemyCatalogRepository(db))


def get_discount_service(db: AsyncSession = Depends(get_db_session)) -> DiscountService:
    return DiscountService(SQLAlchemyDiscountRepository(db))


def get_order_service(db: AsyncSession = Depends(get_db_session)) -> OrderService:
    order_repo = SQLAlchemyOrderRepository(db)
    catalog_repo = SQLAlchemyCatalogRepository(db)
    discount_service = DiscountService(SQLAlchemyDiscountRepository(db))
    return OrderService(order_repo, catalog_repo, discount_service)

def get_auth_service(db: AsyncSession = Depends(get_db_session)) -> AuthService:
    return AuthService(SQLAlchemyAuthRepository(db))

async def get_current_user(
    token: str = Depends(oauth2_scheme),
    service: AuthService = Depends(get_auth_service),
) -> UserEntity:
    return await service.get_current_user(token)

async def require_admin(user: UserEntity = Depends(get_current_user)) -> UserEntity:
    if not user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator privileges required.",
        )
    return user