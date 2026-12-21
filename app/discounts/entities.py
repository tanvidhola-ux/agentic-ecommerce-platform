# app/discounts/entities.py
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional


@dataclass
class DiscountEntity:
    code: str
    discount_type: str
    value: float
    min_order_amount: float = 0.0
    max_cap: Optional[float] = None
    description: Optional[str] = None
    max_uses: Optional[int] = None
    times_used: int = 0
    expires_at: Optional[datetime] = None
    is_active: bool = True
    id: Optional[int] = None
    created_at: Optional[datetime] = None

    def is_valid_for(self, order_total: Decimal | float) -> bool:
        """Pure business check: can this discount be applied to this order total?"""
        if not self.is_active:
            return False
        if self.expires_at and datetime.now(timezone.utc) > self.expires_at:
            return False
        if self.max_uses is not None and self.times_used >= self.max_uses:
            return False
        if Decimal(str(order_total)) < Decimal(str(self.min_order_amount)):
            return False
        return True
