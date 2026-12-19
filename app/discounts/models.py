# app/discounts/models.py
import datetime
from typing import Optional
from sqlalchemy import String, Boolean, DateTime, Float, Integer
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func
from app.core.database import Base


class Discount(Base):
    __tablename__ = "discounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    code: Mapped[str] = mapped_column(String(50), unique=True, index=True, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    # Tells our Factory which Strategy to build: "percentage", "flat", or "bank_offer"
    discount_type: Mapped[str] = mapped_column(String(50), nullable=False)

    # The discount number (e.g., 20.0 for 20%, or 250.0 for ₹250 off)
    value: Mapped[float] = mapped_column(Float, nullable=False)

    # Optional cap for percentage/bank offers (e.g., 10% off up to ₹1000)
    max_cap: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    # Validity rules
    min_order_amount: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    max_uses: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    times_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    expires_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
