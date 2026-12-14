from sqlalchemy import String, Boolean, DateTime, ForeignKey, Integer
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func
from app.auth.models import User
from app.catalog.models import Product
from app.core.database import Base
import datetime
from typing import List

class Cart(Base):
    __tablename__ = "carts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    # 1. 🌟 One-to-One (1:1) Relationship back to User
    # `unique=True` on `user_id` guarantees that a single user can have exactly ONE active cart in the system.
    # `ondelete="CASCADE"` guarantees that if a user account is deleted, their cart row is automatically deleted too.
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    user: Mapped["User"] = relationship("User")

    # 2. 🌟 One-to-Many (1:N) Relationship to CartItem
    # A single cart contains many individual items (products and their quantities)
    items: Mapped[List["CartItem"]] = relationship(
        "CartItem", back_populates="cart", cascade="all, delete-orphan"
    )

class CartItem(Base):
    __tablename__ = "cart_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    
    # 1. Quantity Tracker
    # Enforces that we track the exact count of items a user wants to purchase.
    quantity: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    # 2. Foreign Key linking back to the parent Cart (N:1)
    cart_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("carts.id", ondelete="CASCADE"), nullable=False
    )
    cart: Mapped["Cart"] = relationship("Cart", back_populates="items")

    # 3. Foreign Key linking to the Product (N:1)
    # Each row inside our cart list points to a specific physical product.
    product_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("products.id", ondelete="CASCADE"), nullable=False
    )
    # We load the product details directly using relationship
    product: Mapped["Product"] = relationship("Product")
