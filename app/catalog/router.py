# app/catalog/router.py
from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List, Optional
from app.catalog.schemas import (
    CategoryCreate, CategoryOut, CategoryDetailOut,
    ProductCreate, ProductOut, ProductDetailOut
)
from app.catalog.service import CatalogService

router = APIRouter(prefix="/catalog", tags=["Product Catalog"])

from app.core.dependencies import get_catalog_service

@router.post("/categories", response_model=CategoryOut, status_code=status.HTTP_201_CREATED)
async def create_category(
    category_data: CategoryCreate,
    service: CatalogService = Depends(get_catalog_service)
):
    return await service.create_category(category_data)

@router.get("/categories", response_model=List[CategoryOut])
async def list_categories(service: CatalogService = Depends(get_catalog_service)):
    return await service.list_categories()

@router.get("/categories/{slug}", response_model=CategoryDetailOut)
async def get_category_details(
    slug: str,
    service: CatalogService = Depends(get_catalog_service)
):
    return await service.get_category_details(slug)

@router.post("/products", response_model=ProductOut, status_code=status.HTTP_201_CREATED)
async def create_product(
    product_data: ProductCreate,
    service: CatalogService = Depends(get_catalog_service)
):
    return await service.create_product(product_data)

@router.get("/products", response_model=List[ProductOut])
async def list_products(
    category_slug: Optional[str] = None,
    search: Optional[str] = None,
    sort: Optional[str] = None,
    page: int = 1,
    limit: int = 10,
    service: CatalogService = Depends(get_catalog_service)
):
    return await service.list_products(category_slug, search, sort, page, limit)

@router.get("/products/{slug}", response_model=ProductDetailOut)
async def get_product_details(
    slug: str,
    service: CatalogService = Depends(get_catalog_service)
):
    return await service.get_product_details(slug)
