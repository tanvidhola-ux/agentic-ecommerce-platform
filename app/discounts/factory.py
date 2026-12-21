# app/discounts/factory.py
from abc import ABC, abstractmethod
from decimal import Decimal
from typing import Dict, Type
from app.discounts.entities import DiscountEntity


class AbstractDiscountStrategy(ABC):
    @abstractmethod
    def calculate_discount_amount(self, discount: DiscountEntity, order_total: Decimal) -> Decimal:
        pass


class DiscountStrategyFactory:
    _registry: Dict[str, Type[AbstractDiscountStrategy]] = {}

    @classmethod
    def register(cls, discount_type: str):
        def decorator(strategy_cls: Type[AbstractDiscountStrategy]):
            cls._registry[discount_type.lower()] = strategy_cls
            return strategy_cls
        return decorator

    @classmethod
    def get_strategy(cls, discount: DiscountEntity) -> AbstractDiscountStrategy:
        strategy_cls = cls._registry.get(discount.discount_type.lower())
        if not strategy_cls:
            raise ValueError(f"Unsupported discount type: '{discount.discount_type}'.")
        return strategy_cls()
