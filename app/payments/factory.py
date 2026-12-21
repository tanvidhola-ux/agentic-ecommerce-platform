# app/payments/factory.py
from typing import Dict, Type
from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal
from typing import Optional


@dataclass
class PaymentResult:
    success: bool
    transaction_id: str
    status: str  # "Paid" or "Pending"
    message: str


class AbstractPaymentGateway(ABC):
    @abstractmethod
    async def charge(
        self, amount: Decimal, idempotency_key: Optional[str] = None
    ) -> PaymentResult:
        pass

    @abstractmethod
    async def refund(
        self,
        transaction_id: str,
        amount: Decimal,
        idempotency_key: Optional[str] = None,
    ) -> PaymentResult:
        pass

class PaymentGatewayFactory:
    _registry: Dict[str, Type[AbstractPaymentGateway]] = {}

    @classmethod
    def register(cls, method_name: str):
        def decorator(gateway_cls: Type[AbstractPaymentGateway]):
            cls._registry[method_name.lower()] = gateway_cls
            return gateway_cls
        return decorator

    @classmethod
    def get_gateway(cls, method_name: str) -> AbstractPaymentGateway:
        gateway_cls = cls._registry.get(method_name.lower())
        if not gateway_cls:
            supported = ", ".join(cls._registry.keys())
            raise ValueError(f"Unsupported payment method '{method_name}'. Supported: {supported}")
        return gateway_cls()
