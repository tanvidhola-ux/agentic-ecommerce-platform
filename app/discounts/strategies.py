# app/discounts/strategies.py
from abc import ABC, abstractmethod
from app.discounts.entities import DiscountEntity
from app.discounts.factory import DiscountStrategyFactory
from app.discounts.factory import AbstractDiscountStrategy, DiscountStrategyFactory


@DiscountStrategyFactory.register("percentage")
class PercentageDiscountStrategy(AbstractDiscountStrategy):
    def calculate_discount_amount(self, discount: DiscountEntity, order_total: float) -> float:
        raw = order_total * (discount.value / 100.0)
        if discount.max_cap is not None:
            raw = min(raw, discount.max_cap)
        return round(min(raw, order_total), 2)


@DiscountStrategyFactory.register("flat")
class FlatDiscountStrategy(AbstractDiscountStrategy):
    def calculate_discount_amount(self, discount: DiscountEntity, order_total: float) -> float:
        return round(min(discount.value, order_total), 2)


@DiscountStrategyFactory.register("bank_offer")
class BankOfferStrategy(AbstractDiscountStrategy):
    def calculate_discount_amount(self, discount: DiscountEntity, order_total: float) -> float:
        raw = order_total * (discount.value / 100.0)
        if discount.max_cap is not None:
            raw = min(raw, discount.max_cap)
        return round(min(raw, order_total), 2)
