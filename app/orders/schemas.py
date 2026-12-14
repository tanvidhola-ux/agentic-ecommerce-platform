# app/orders/schemas.py
from datetime import datetime

from pydantic import BaseModel, Field
from typing import List, Optional
from app.catalog.schemas import ProductOut

class CartItemCreate(BaseModel):
    """Schema validating when a client adds a product to their cart."""
    product_id: int
    quantity: int = Field(1, ge=1, description="Quantity must be at least 1")

class CartItemOut(BaseModel):
    """Schema formatting an individual item in the cart response."""
    id: int
    quantity: int
    product: ProductOut  # Automatically nests complete product details!

    # 🌟 DYNAMIC FIELD: Pydantic computes this on-the-fly!
    subtotal: float = Field(..., description="Computed as product price * quantity")

    @classmethod
    def from_orm_custom(cls, obj):
        """Custom parser to calculate subtotals dynamically from database objects."""
        return cls(
            id=obj.id,
            quantity=obj.quantity,
            product=ProductOut.model_validate(obj.product),
            subtotal=round(obj.product.price * obj.quantity, 2)
        )

class CartOut(BaseModel):
    """Schema representing the complete shopping cart payload."""
    id: int
    items: List[CartItemOut]
    grand_total: float = Field(..., description="Sum of all item subtotals")

    @classmethod
    def from_orm_custom(cls, cart_obj):
        """Custom parser to compile cart items and calculate the grand total."""
        items_list = [CartItemOut.from_orm_custom(item) for item in cart_obj.items]
        grand_total = round(sum(item.subtotal for item in items_list), 2)
        return cls(
            id=cart_obj.id,
            items=items_list,
            grand_total=grand_total
        )


class OrderCreate(BaseModel):
    """Schema validating incoming checkout requests."""
    address_id: int
    payment_method: str = Field("Cash on Delivery", description="e.g., 'Cash on Delivery' or 'Mock Online'")

class OrderItemOut(BaseModel):
    """Schema formatting historical order items."""
    id: int
    product_id: Optional[int]
    quantity: int
    price_at_purchase: float

    class Config:
        from_attributes = True

class OrderOut(BaseModel):
    """Schema formatting the final order response."""
    id: int
    order_id: str
    shipping_address: str
    payment_method: str
    payment_status: str
    order_status: str
    total_price: float
    created_at: datetime
    items: list[OrderItemOut]

    class Config:
        from_attributes = True
