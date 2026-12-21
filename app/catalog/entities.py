# app/catalog/entities.py
from dataclasses import dataclass,field
from datetime import datetime
from decimal import Decimal
from typing import List, Optional, Dict, Any

@dataclass
class CategoryEntity:
    name: str
    slug: str
    id: Optional[int] = None
    created_at: Optional[datetime] = None
    # Populated ONLY when viewing a single category's details
    products: List["ProductEntity"] = field(default_factory=list)

@dataclass
class ProductEntity:
    name: str
    slug: str
    price: Decimal
    stock: int
    category_id: int
    description: Optional[str] = None
    brand: Optional[str] = None
    image_url: Optional[str] = None
    is_available: bool = True
    attributes: Optional[Dict[str, Any]] = None
    id: Optional[int] = None
    created_at: Optional[datetime] = None
    category: Optional[CategoryEntity] = None

    # Pure business logic method inside the Domain Entity!
    def is_in_stock(self, requested_qty: int = 1) -> bool:
        return self.is_available and self.stock >= requested_qty
