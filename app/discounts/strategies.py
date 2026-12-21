# app/discounts/strategies.py
from abc import ABC, abstractmethod
from decimal import Decimal, ROUND_HALF_UP
from app.discounts.entities import DiscountEntity
from app.discounts.factory import AbstractDiscountStrategy, DiscountStrategyFactory


@DiscountStrategyFactory.register("percentage")
class PercentageDiscountStrategy(AbstractDiscountStrategy):
    def calculate_discount_amount(self, discount: DiscountEntity, order_total: Decimal) -> Decimal:
        order_total = Decimal(str(order_total))
        raw = order_total * Decimal(str(discount.value)) / Decimal("100")
        if discount.max_cap is not None:
            raw = min(raw, Decimal(str(discount.max_cap)))
        return min(raw, order_total).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


@DiscountStrategyFactory.register("flat")
class FlatDiscountStrategy(AbstractDiscountStrategy):
    def calculate_discount_amount(self, discount: DiscountEntity, order_total: Decimal) -> Decimal:
        return min(Decimal(str(discount.value)), Decimal(str(order_total))).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )


@DiscountStrategyFactory.register("bank_offer")
class BankOfferStrategy(AbstractDiscountStrategy):
    def calculate_discount_amount(self, discount: DiscountEntity, order_total: Decimal) -> Decimal:
        order_total = Decimal(str(order_total))
        raw = order_total * Decimal(str(discount.value)) / Decimal("100")
        if discount.max_cap is not None:
            raw = min(raw, Decimal(str(discount.max_cap)))
        return min(raw, order_total).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
