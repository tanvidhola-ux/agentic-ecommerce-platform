# app/orders/entities.py
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import List, Optional


def quantize_money(value: Decimal | float | int) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


@dataclass
class CartItemEntity:
    product_id: int
    quantity: int
    product_name: str = ""
    product_price: Decimal = Decimal("0.00")
    product_stock: int = 0
    is_available: bool = True
    id: Optional[int] = None

    @property
    def subtotal(self) -> Decimal:
        return quantize_money(self.product_price * self.quantity)


@dataclass
class CartEntity:
    user_id: int
    id: Optional[int] = None
    items: List[CartItemEntity] = field(default_factory=list)

    @property
    def grand_total(self) -> Decimal:
        return quantize_money(sum((item.subtotal for item in self.items), Decimal("0.00")))


@dataclass
class OrderItemEntity:
    product_id: Optional[int]
    quantity: int
    price_at_purchase: Decimal
    product_name: str = ""
    id: Optional[int] = None


@dataclass
class OrderEntity:
    order_id: str
    user_id: int
    shipping_address: str
    payment_method: str
    payment_status: str
    order_status: str
    total_price: Decimal
    id: Optional[int] = None
    created_at: Optional[datetime] = None
    items: List[OrderItemEntity] = field(default_factory=list)
    user_email: Optional[str] = None


@dataclass
class CheckoutClaimEntity:
    user_id: int
    idempotency_key: str
    request_fingerprint: Optional[str]
    status: str
    order: Optional[OrderEntity] = None
    failure_status: Optional[int] = None
    failure_message: Optional[str] = None
    lease_expires_at: Optional[datetime] = None


