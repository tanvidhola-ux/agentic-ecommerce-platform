# app/catalog/service.py
from typing import List, Optional
from fastapi import HTTPException, status

from app.catalog.repository import AbstractCatalogRepository
from app.catalog.entities import CategoryEntity, ProductEntity
from app.catalog.filters import AttributeFilters
from app.catalog.schemas import CategoryCreate, ProductCreate, ProductUpdate
from app.core.events import event_bus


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
            brand=product_data.brand,
            image_url=product_data.image_url,
            price=product_data.price,
            stock=product_data.stock,
            is_available=product_data.is_available,
            attributes=product_data.attributes,
            category_id=product_data.category_id
        )
        product = await self.repo.create_product(entity)
        await event_bus.publish("product_upserted", {
            "id": product.id, "name": product.name, "slug": product.slug,
            "description": product.description, "price": product.price,
            "stock": product.stock, "brand": product.brand, "attributes": product.attributes,
        })
        return product
        

    async def update_product(self, product_id: int, data: ProductUpdate) -> ProductEntity:
        product = await self.repo.update_product(
            product_id, data.model_dump(exclude_unset=True)
        )
        if product:
            await event_bus.publish("product_upserted", {
                "id": product.id, "name": product.name, "slug": product.slug,
                "description": product.description, "price": product.price,
                "stock": product.stock, "brand": product.brand, "attributes": product.attributes,
            })
        if not product:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Product with ID {product_id} not found.",
            )
        return product

    async def delete_product(self, product_id: int) -> None:
        deleted = await self.repo.delete_product(product_id)
        if not deleted:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Product with ID {product_id} not found.",
            )

        await event_bus.publish("product_deleted", {"id": product_id})

    async def list_products(
        self,
        category_slug: Optional[str] = None,
        search: Optional[str] = None,
        brand: Optional[str] = None,
        min_price: Optional[float] = None,
        max_price: Optional[float] = None,
        in_stock_only: bool = False,
        attr_key: Optional[str] = None,
        attr_value: Optional[str] = None,
        sort: Optional[str] = None,
        page: int = 1,
        limit: Optional[int] = 10,
        attributes: AttributeFilters | None = None,
    ) -> List[ProductEntity]:
        return await self.repo.list_products(
            category_slug=category_slug,
            search=search,
            brand=brand,
            min_price=min_price,
            max_price=max_price,
            in_stock_only=in_stock_only,
            attributes=attributes,
            attr_key=attr_key,
            attr_value=attr_value,
            sort=sort,
            page=page,
            limit=limit,
        )

    async def get_product_details(self, slug: str) -> ProductEntity:
        product = await self.repo.get_product_by_slug(slug)
        if not product:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Product '{slug}' not found."
            )
        return product

    async def get_product_details_by_id(self, product_id: int) -> ProductEntity:
        product = await self.repo.get_product_by_id(product_id)
        if not product:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Product not found.",
            )
        return product
