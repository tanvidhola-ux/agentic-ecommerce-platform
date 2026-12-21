# app/orders/schemas.py
from pydantic import BaseModel, Field, ConfigDict
from typing import List, Optional
from datetime import datetime


class CartItemCreate(BaseModel):
    product_id: int
    quantity: int = Field(1, ge=1)


class CartItemOut(BaseModel):
    id: int
    product_id: int
    product_name: str
    product_price: float
    quantity: int
    subtotal: float

    model_config = ConfigDict(from_attributes=True)


class CartOut(BaseModel):
    id: int
    items: List[CartItemOut]
    grand_total: float

    model_config = ConfigDict(from_attributes=True)


class OrderCreate(BaseModel):
    address_id: int
    payment_method: str = Field("cod", description="e.g., 'cod', 'stripe', 'razorpay'")
    coupon_code: Optional[str] = Field(None, description="Leave blank to auto-apply best offer!")


class CheckoutPreviewOut(BaseModel):
    subtotal: float
    discount_code: Optional[str]
    discount_amount: float
    final_total: float
    items_count: int


class OrderStatusUpdate(BaseModel):
    new_status: str


class OrderItemOut(BaseModel):
    id: int
    product_id: Optional[int]
    product_name: str
    quantity: int
    price_at_purchase: float

    model_config = ConfigDict(from_attributes=True)


class OrderOut(BaseModel):
    id: int
    order_id: str
    shipping_address: str
    payment_method: str
    payment_status: str
    order_status: str
    total_price: float
    created_at: datetime
    items: List[OrderItemOut]

    model_config = ConfigDict(from_attributes=True)
