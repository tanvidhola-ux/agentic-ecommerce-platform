# app/orders/entities.py
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional


@dataclass
class CartItemEntity:
    product_id: int
    quantity: int
    product_name: str = ""
    product_price: float = 0.0
    product_stock: int = 0
    is_available: bool = True
    id: Optional[int] = None

    @property
    def subtotal(self) -> float:
        return round(self.product_price * self.quantity, 2)


@dataclass
class CartEntity:
    user_id: int
    id: Optional[int] = None
    items: List[CartItemEntity] = field(default_factory=list)

    @property
    def grand_total(self) -> float:
        return round(sum(item.subtotal for item in self.items), 2)


@dataclass
class OrderItemEntity:
    product_id: Optional[int]
    quantity: int
    price_at_purchase: float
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
    total_price: float
    id: Optional[int] = None
    created_at: Optional[datetime] = None
    items: List[OrderItemEntity] = field(default_factory=list)
