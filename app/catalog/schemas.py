# app/catalog/schemas.py
from pydantic import BaseModel, Field, ConfigDict
from typing import Optional, Dict, Any, List
from datetime import datetime

# ==========================================
# CATEGORY SCHEMAS
# ==========================================

class CategoryBase(BaseModel):
    name: str = Field(..., min_length=2, max_length=100)
    slug: str = Field(..., min_length=2, max_length=100, pattern="^[a-z0-9-]+$")

class CategoryCreate(CategoryBase):
    pass

class CategoryOut(CategoryBase):
    id: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ==========================================
# PRODUCT SCHEMAS
# ==========================================

class ProductBase(BaseModel):
    name: str = Field(..., min_length=2, max_length=255)
    slug: str = Field(..., min_length=2, max_length=255, pattern="^[a-z0-9-]+$")
    description: Optional[str] = Field(None, max_length=1000)
    price: float = Field(..., gt=0.0, description="Price must be greater than 0")
    stock: int = Field(0, ge=0, description="Stock cannot be negative")
    is_available: bool = True
    attributes: Optional[Dict[str, Any]] = Field(None, description="Flexible product specs")

class ProductCreate(ProductBase):
    category_id: int

class ProductOut(ProductBase):
    id: int
    category_id: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ==========================================
# DETAIL SCHEMAS (With Nested Relationships)
# ==========================================

class CategoryDetailOut(CategoryOut):
    products: List[ProductOut] = []

class ProductDetailOut(ProductOut):
    category: Optional[CategoryOut] = None
