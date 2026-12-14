# app/catalog/router.py
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from typing import List, Optional

from app.core.database import get_db_session
from app.catalog.models import Category, Product
from app.catalog.schemas import CategoryCreate, CategoryOut, ProductCreate, ProductOut

router = APIRouter(prefix="/catalog", tags=["Product Catalog"])

# --- CATEGORY ENDPOINTS ---

@router.post("/categories", response_model=CategoryOut, status_code=status.HTTP_201_CREATED)
async def create_category(
    category_data: CategoryCreate,
    db: AsyncSession = Depends(get_db_session)
):
    """
    Creates a new product category (e.g., 'Laptops' with slug 'laptops').
    """
    # 1. Check if category name or slug already exists
    query = select(Category).where(
        (Category.name == category_data.name) | (Category.slug == category_data.slug)
    )
    result = await db.execute(query)
    existing_category = result.scalars().first()
    
    if existing_category:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Category name or slug already exists."
        )

    # 2. Instantiate and save
    new_category = Category(
        name=category_data.name,
        slug=category_data.slug
    )
    db.add(new_category)
    await db.commit()
    await db.refresh(new_category)
    return new_category

@router.get("/categories", response_model=List[CategoryOut])
async def list_categories(db: AsyncSession = Depends(get_db_session)):
    """
    Returns a list of all available categories.
    """
    query = select(Category)
    result = await db.execute(query)
    return result.scalars().all()


# --- PRODUCT ENDPOINTS ---

@router.post("/products", response_model=ProductOut, status_code=status.HTTP_201_CREATED)
async def create_product(
    product_data: ProductCreate,
    db: AsyncSession = Depends(get_db_session)
):
    """
    Creates a new product belonging to a specific category.
    Includes our hybrid flexible 'attributes' column for dynamic specifications.
    """
    # 1. Verify that the parent category exists (Referential Integrity!)
    category_query = select(Category).where(Category.id == product_data.category_id)
    category_result = await db.execute(category_query)
    parent_category = category_result.scalars().first()
    
    if not parent_category:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Category with ID {product_data.category_id} not found."
        )

    # 2. Check if product slug is already taken
    slug_query = select(Product).where(Product.slug == product_data.slug)
    slug_result = await db.execute(slug_query)
    existing_product = slug_result.scalars().first()
    
    if existing_product:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Product slug must be unique."
        )

    # 3. Instantiate and save our hybrid product
    new_product = Product(
        name=product_data.name,
        slug=product_data.slug,
        description=product_data.description,
        price=product_data.price,
        stock=product_data.stock,
        is_available=product_data.is_available,
        attributes=product_data.attributes,  # 🌟 Dynamic JSON Specifications!
        category_id=product_data.category_id
    )
    db.add(new_product)
    await db.commit()
    await db.refresh(new_product)
    return new_product

@router.get("/products", response_model=List[ProductOut])
async def list_products(
    category_slug: Optional[str] = None,
    db: AsyncSession = Depends(get_db_session)
):
    """
    Lists all products, optionally filtered by category slug.
    Uses an optimized SQL JOIN for high-performance query scaling.
    """
    if category_slug:
        # High performance Relational Inner Join
        query = select(Product).join(Category).where(Category.slug == category_slug)
    else:
        query = select(Product)
        
    result = await db.execute(query)
    return result.scalars().all()
