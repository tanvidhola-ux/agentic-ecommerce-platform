# app/discounts/repository.py
from abc import ABC, abstractmethod
from typing import List, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.discounts.models import Discount
from app.discounts.entities import DiscountEntity


class AbstractDiscountRepository(ABC):
    @abstractmethod
    async def create_discount(self, discount: DiscountEntity) -> DiscountEntity:
        pass

    @abstractmethod
    async def list_active_discounts(self) -> List[DiscountEntity]:
        pass

    @abstractmethod
    async def get_by_code(self, code: str) -> Optional[DiscountEntity]:
        pass

    @abstractmethod
    async def increment_usage(self, discount_id: int) -> None:
        pass


class SQLAlchemyDiscountRepository(AbstractDiscountRepository):
    def __init__(self, db: AsyncSession):
        self.db = db

    def _to_entity(self, model: Discount) -> DiscountEntity:
        return DiscountEntity(
            id=model.id, code=model.code, description=model.description,
            discount_type=model.discount_type, value=model.value, max_cap=model.max_cap,
            min_order_amount=model.min_order_amount, max_uses=model.max_uses,
            times_used=model.times_used, expires_at=model.expires_at,
            is_active=model.is_active, created_at=model.created_at
        )

    async def create_discount(self, discount: DiscountEntity) -> DiscountEntity:
        model = Discount(
            code=discount.code.upper(), description=discount.description,
            discount_type=discount.discount_type, value=discount.value,
            max_cap=discount.max_cap, min_order_amount=discount.min_order_amount,
            max_uses=discount.max_uses, expires_at=discount.expires_at,
            is_active=discount.is_active
        )
        self.db.add(model)
        await self.db.commit()
        await self.db.refresh(model)
        return self._to_entity(model)

    async def list_active_discounts(self) -> List[DiscountEntity]:
        result = await self.db.execute(select(Discount).where(Discount.is_active == True))
        return [self._to_entity(m) for m in result.scalars().all()]

    async def get_by_code(self, code: str) -> Optional[DiscountEntity]:
        result = await self.db.execute(select(Discount).where(Discount.code == code.upper()))
        model = result.scalars().first()
        return self._to_entity(model) if model else None

    async def increment_usage(self, discount_id: int) -> None:
        result = await self.db.execute(select(Discount).where(Discount.id == discount_id))
        model = result.scalars().first()
        if model:
            model.times_used += 1
            await self.db.commit()
