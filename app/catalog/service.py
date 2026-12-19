# app/catalog/service.py
from typing import List, Optional
from fastapi import HTTPException, status

from app.catalog.repository import AbstractCatalogRepository
from app.catalog.entities import CategoryEntity, ProductEntity
from app.catalog.schemas import CategoryCreate, ProductCreate


class CatalogService:
    def __init__(self, repository: AbstractCatalogRepository):
        self.repo = repository

    async def create_category(self, category_data: CategoryCreate) -> CategoryEntity:
        existing = await self.repo.get_category_by_name_or_slug(
            category_data.name, category_data.slug
        )
        if existing:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Category name or slug already exists."
            )
        entity = CategoryEntity(name=category_data.name, slug=category_data.slug)
        return await self.repo.create_category(entity)

    async def list_categories(self) -> List[CategoryEntity]:
        return await self.repo.list_categories()

    async def get_category_details(self, slug: str) -> CategoryEntity:
        category = await self.repo.get_category_by_slug(slug)
        if not category:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Category '{slug}' not found."
            )
        return category

    async def create_product(self, product_data: ProductCreate) -> ProductEntity:
        parent_cat = await self.repo.get_category_by_id(product_data.category_id)
        if not parent_cat:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Category with ID {product_data.category_id} not found."
            )
        existing_prod = await self.repo.get_product_by_slug(product_data.slug)
        if existing_prod:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Product slug must be unique."
            )
        entity = ProductEntity(
            name=product_data.name,
            slug=product_data.slug,
            description=product_data.description,
            price=product_data.price,
            stock=product_data.stock,
            is_available=product_data.is_available,
            attributes=product_data.attributes,
            category_id=product_data.category_id
        )
        return await self.repo.create_product(entity)

    async def list_products(
        self, category_slug: Optional[str], search: Optional[str],
        sort: Optional[str], page: int, limit: int
    ) -> List[ProductEntity]:
        return await self.repo.list_products(category_slug, search, sort, page, limit)

    async def get_product_details(self, slug: str) -> ProductEntity:
        product = await self.repo.get_product_by_slug(slug)
        if not product:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Product '{slug}' not found."
            )
        return product
