# app/orders/models.py
from decimal import Decimal
from sqlalchemy import String, Boolean, DateTime, ForeignKey, Integer, Numeric, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func
from app.auth.models import User
from app.catalog.models import Product
from app.core.database import Base
import datetime
from typing import List, Optional

class Cart(Base):
    __tablename__ = "carts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    # 1:1 Relationship back to User
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    user: Mapped["User"] = relationship("User")

    # 1:N Relationship to CartItem
    items: Mapped[List["CartItem"]] = relationship(
        "CartItem", back_populates="cart", cascade="all, delete-orphan"
    )

class CartItem(Base):
    __tablename__ = "cart_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    quantity: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    # Foreign Key linking back to parent Cart
    cart_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("carts.id", ondelete="CASCADE"), nullable=False
    )
    cart: Mapped["Cart"] = relationship("Cart", back_populates="items")

    # Foreign Key linking to the Product
    product_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("products.id", ondelete="CASCADE"), nullable=False
    )
    product: Mapped["Product"] = relationship("Product")

class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_id", name="uq_orders_user_idempotency"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    
    # Unique Public Order ID (e.g., "ORD-2026-X8F2B")
    # We expose this to the user instead of our database internal integer 'id' for security.
    order_id: Mapped[str] = mapped_column(String(50), unique=True, index=True, nullable=False)
    idempotency_id: Mapped[Optional[str]] = mapped_column(String(100), index=True, nullable=True)
    
    shipping_address: Mapped[str] = mapped_column(String(500), nullable=False)
    payment_method: Mapped[str] = mapped_column(String(50), default="Cash on Delivery", nullable=False)
    payment_status: Mapped[str] = mapped_column(String(50), default="Pending", nullable=False)
    order_status: Mapped[str] = mapped_column(String(50), default="Processing", nullable=False)
    total_price: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    # Foreign Key linking back to User
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    user: Mapped["User"] = relationship("User")

    # 1:N Relationship to OrderItem
    items: Mapped[List["OrderItem"]] = relationship(
        "OrderItem", back_populates="order", cascade="all, delete-orphan"
    )

class OrderItem(Base):
    __tablename__ = "order_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    
    # 🌟 Snapshotted Price at the Moment of Purchase!
    price_at_purchase: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)

    # Foreign Key linking back to parent Order
    order_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("orders.id", ondelete="CASCADE"), nullable=False
    )
    order: Mapped["Order"] = relationship("Order", back_populates="items")

    # Foreign Key linking to Product
    # ondelete="SET NULL" ensures that if a product is deleted from the store, 
    # the user's historical order record is NOT deleted.
    product_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("products.id", ondelete="SET NULL"), nullable=True 
    )
    product: Mapped["Product"] = relationship("Product")


class CheckoutIdempotencyRecord(Base):
    __tablename__ = "checkout_idempotency_records"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "idempotency_key", name="uq_checkout_idempotency_user_key"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    idempotency_key: Mapped[str] = mapped_column(String(100), nullable=False)
    request_fingerprint: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="processing", nullable=False)
    order_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("orders.id", ondelete="SET NULL"), unique=True, nullable=True
    )
    failure_status: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    failure_message: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    lease_expires_at: Mapped[Optional[datetime.datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    order: Mapped[Optional["Order"]] = relationship("Order")


