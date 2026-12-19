# app/discounts/schemas.py
from pydantic import BaseModel, Field, ConfigDict
from typing import Optional
from datetime import datetime


class DiscountCreate(BaseModel):
    code: str = Field(..., min_length=2, max_length=50)
    description: Optional[str] = Field(None, max_length=255)
    discount_type: str = Field(..., pattern="^(percentage|flat|bank_offer)$")
    value: float = Field(..., gt=0.0)
    max_cap: Optional[float] = Field(None, gt=0.0)
    min_order_amount: float = Field(0.0, ge=0.0)
    max_uses: Optional[int] = Field(None, gt=0)
    expires_at: Optional[datetime] = None


class DiscountOut(BaseModel):
    id: int
    code: str
    description: Optional[str]
    discount_type: str
    value: float
    max_cap: Optional[float]
    min_order_amount: float
    is_active: bool
    expires_at: Optional[datetime]

    model_config = ConfigDict(from_attributes=True)
