# app/catalog/repository.py
from abc import ABC, abstractmethod
from typing import List, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from app.catalog.models import Category, Product
from app.catalog.entities import CategoryEntity, ProductEntity
from app.catalog.filters import AttributeFilters, attribute_matches


# 1. THE RULEBOOK (Abstract Base Class)
class AbstractCatalogRepository(ABC):
    @abstractmethod
    async def get_category_by_name_or_slug(self, name: str, slug: str) -> Optional[CategoryEntity]:
        pass

    @abstractmethod
    async def create_category(self, category: CategoryEntity) -> CategoryEntity:
        pass

    @abstractmethod
    async def list_categories(self) -> List[CategoryEntity]:
        pass

    @abstractmethod
    async def get_category_by_id(self, category_id: int) -> Optional[CategoryEntity]:
        pass

    @abstractmethod
    async def get_category_by_slug(self, slug: str) -> Optional[CategoryEntity]:
        pass

    @abstractmethod
    async def get_product_by_slug(self, slug: str) -> Optional[ProductEntity]:
        pass

    @abstractmethod
    async def get_product_by_id(self, product_id: int) -> Optional[ProductEntity]:
        pass

    @abstractmethod
    async def create_product(self, product: ProductEntity) -> ProductEntity:
        pass

    @abstractmethod
    async def update_product(self, product_id: int, updates: dict) -> Optional[ProductEntity]:
        pass

    @abstractmethod
    async def delete_product(self, product_id: int) -> bool:
        pass

    @abstractmethod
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
        pass


# 2. THE REAL WORKER (SQLAlchemy Implementation)
class SQLAlchemyCatalogRepository(AbstractCatalogRepository):
    def __init__(self, db: AsyncSession):
        self.db = db

    # Mappers: copy fields from SQLAlchemy Model -> pure Entity
    def _to_category_entity(self, model: Category) -> CategoryEntity:
        return CategoryEntity(
            id=model.id, name=model.name, slug=model.slug, created_at=model.created_at
        )

    def _to_product_entity(self, model: Product) -> ProductEntity:
        return ProductEntity(
            id=model.id, name=model.name, slug=model.slug,
            description=model.description, brand=model.brand, image_url=model.image_url,
            price=model.price, stock=model.stock,
            is_available=model.is_available, attributes=model.attributes,
            category_id=model.category_id, created_at=model.created_at
        )

    async def get_category_by_name_or_slug(self, name: str, slug: str) -> Optional[CategoryEntity]:
        query = select(Category).where((Category.name == name) | (Category.slug == slug))
        result = await self.db.execute(query)
        model = result.scalars().first()
        return self._to_category_entity(model) if model else None

    async def create_category(self, category: CategoryEntity) -> CategoryEntity:
        new_model = Category(name=category.name, slug=category.slug)
        self.db.add(new_model)
        await self.db.commit()
        await self.db.refresh(new_model)
        return self._to_category_entity(new_model)

    async def list_categories(self) -> List[CategoryEntity]:
        result = await self.db.execute(select(Category))
        return [self._to_category_entity(m) for m in result.scalars().all()]

    async def get_category_by_id(self, category_id: int) -> Optional[CategoryEntity]:
        result = await self.db.execute(select(Category).where(Category.id == category_id))
        model = result.scalars().first()
        return self._to_category_entity(model) if model else None

    async def get_category_by_slug(self, slug: str) -> Optional[CategoryEntity]:
        query = select(Category).where(Category.slug == slug).options(
            selectinload(Category.products)
        )
        result = await self.db.execute(query)
        model = result.scalars().first()
        if not model:
            return None
        entity = self._to_category_entity(model)
        entity.products = [self._to_product_entity(p) for p in model.products]
        return entity

    async def get_product_by_slug(self, slug: str) -> Optional[ProductEntity]:
        query = select(Product).where(Product.slug == slug).options(
            selectinload(Product.category)
        )
        result = await self.db.execute(query)
        model = result.scalars().first()
        if not model:
            return None
        entity = self._to_product_entity(model)
        if model.category:
            entity.category = self._to_category_entity(model.category)
        return entity

    async def create_product(self, product: ProductEntity) -> ProductEntity:
        new_model = Product(
            name=product.name, slug=product.slug, description=product.description,
            brand=product.brand, image_url=product.image_url,
            price=product.price, stock=product.stock, is_available=product.is_available,
            attributes=product.attributes, category_id=product.category_id
        )
        self.db.add(new_model)
        await self.db.commit()
        await self.db.refresh(new_model)
        return self._to_product_entity(new_model)

    async def update_product(self, product_id: int, updates: dict) -> Optional[ProductEntity]:
        result = await self.db.execute(select(Product).where(Product.id == product_id))
        model = result.scalars().first()
        if not model:
            return None

        editable_fields = {
            "name", "description", "brand", "image_url", "price", "stock",
            "is_available", "attributes", "category_id",
        }
        for field, value in updates.items():
            if field not in editable_fields:
                raise ValueError(f"Unsupported product field: {field}")
            setattr(model, field, value)

        await self.db.commit()
        await self.db.refresh(model)
        return self._to_product_entity(model)

    async def delete_product(self, product_id: int) -> bool:
        result = await self.db.execute(select(Product).where(Product.id == product_id))
        model = result.scalars().first()
        if not model:
            return False
        await self.db.delete(model)
        await self.db.commit()
        return True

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
        query = select(Product)
        if category_slug:
            query = query.join(Category).where(Category.slug == category_slug)
        if search:
            query = query.where(
                (Product.name.ilike(f"%{search}%")) | (Product.description.ilike(f"%{search}%"))
            )
        if brand:
            query = query.where(Product.brand.ilike(brand))
        if min_price is not None:
            query = query.where(Product.price >= min_price)
        if max_price is not None:
            query = query.where(Product.price <= max_price)
        if in_stock_only:
            query = query.where(Product.stock > 0, Product.is_available.is_(True))

        filters = list((attributes or {}).items())
        if attr_key and attr_value:
            # Preserve the original single-attribute API as an extra AND filter.
            filters.append((attr_key, attr_value))
        if filters:
            dialect = self.db.get_bind().dialect.name
            for key, value in filters:
                query = query.where(attribute_matches(dialect, key, value))

        if sort == "price_asc":
            query = query.order_by(Product.price.asc(), Product.id.asc())
        elif sort == "price_desc":
            query = query.order_by(Product.price.desc(), Product.id.asc())
        else:
            query = query.order_by(Product.created_at.desc(), Product.id.desc())

        # SQL handles filtering, sorting and pagination. AI retrieval
        # uses limit=None to get all eligible candidate IDs.
        if limit is not None:
            query = query.offset((page - 1) * limit).limit(limit)

        result = await self.db.execute(query)
        return [self._to_product_entity(model) for model in result.scalars().all()]

    async def get_product_by_id(self, product_id: int) -> Optional[ProductEntity]:
        result = await self.db.execute(select(Product).where(Product.id == product_id))
        model = result.scalars().first()
        if not model:
            return None
        return self._to_product_entity(model)
