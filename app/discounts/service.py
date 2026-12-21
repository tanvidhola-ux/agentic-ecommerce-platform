# app/discounts/service.py
from typing import List, Optional, Tuple
from decimal import Decimal
from fastapi import HTTPException, status

from app.discounts.repository import AbstractDiscountRepository
from app.discounts.entities import DiscountEntity
from app.discounts.schemas import DiscountCreate
from app.discounts.factory import DiscountStrategyFactory


class DiscountService:
    def __init__(self, repository: AbstractDiscountRepository):
        self.repo = repository

    async def create_discount(self, data: DiscountCreate) -> DiscountEntity:
        existing = await self.repo.get_by_code(data.code)
        if existing:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Discount code '{data.code.upper()}' already exists."
            )
        entity = DiscountEntity(
            code=data.code.upper(),
            description=data.description,
            discount_type=data.discount_type,
            value=data.value,
            max_cap=data.max_cap,
            min_order_amount=data.min_order_amount,
            max_uses=data.max_uses,
            expires_at=data.expires_at,
        )
        return await self.repo.create_discount(entity)

    async def list_active_discounts(self) -> List[DiscountEntity]:
        return await self.repo.list_active_discounts()

    async def calculate_best_or_selected_discount(
        self, order_total: Decimal, coupon_code: Optional[str] = None
    ) -> Tuple[Decimal, Optional[DiscountEntity]]:
        """
        Returns (discount_amount, applied_discount_entity).
        - If coupon_code is provided: validates and applies that specific coupon.
        - If coupon_code is None: automatically finds the best applicable offer!
        """
        if coupon_code:
            discount = await self.repo.get_by_code(coupon_code)
            if not discount or not discount.is_valid_for(order_total):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Discount code '{coupon_code}' is invalid, expired, or not applicable."
                )
            strategy = DiscountStrategyFactory.get_strategy(discount)
            amount = strategy.calculate_discount_amount(discount, order_total)
            return amount, discount

        # Auto-pick the best applicable discount!
        active_discounts = await self.repo.list_active_discounts()
        best_amount = Decimal("0.00")
        best_discount = None

        for discount in active_discounts:
            if discount.is_valid_for(order_total):
                strategy = DiscountStrategyFactory.get_strategy(discount)
                amount = strategy.calculate_discount_amount(discount, order_total)
                if amount > best_amount:
                    best_amount = amount
                    best_discount = discount

        return best_amount, best_discount
