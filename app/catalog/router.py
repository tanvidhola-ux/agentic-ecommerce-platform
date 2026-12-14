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

@router.get("/products", response_model=list[ProductOut])
async def list_products(
    category_slug: Optional[str] = None,
    search: Optional[str] = None,  # 🌟 NEW: Keyword search query
    sort: Optional[str] = None,    # 🌟 NEW: Sort option ('price_asc' or 'price_desc')
    page: int = 1,                 # 🌟 NEW: Current page (default 1)
    limit: int = 10,               # 🌟 NEW: Items per page (default 10)
    db: AsyncSession = Depends(get_db_session)
):
    """
    Lists all products with advanced filtering, sorting, and pagination.
    - Category Filter: ?category_slug=laptops
    - Keyword Search: ?search=macbook
    - Price Sort: ?sort=price_asc or ?sort=price_desc
    - Pagination: ?page=1&limit=10
    """
    # 1. Base Query
    query = select(Product)

    # 2. Apply Category Slug Filter (using JOIN)
    if category_slug:
        query = query.join(Category).where(Category.slug == category_slug)

    # 3. Apply Case-Insensitive Keyword Search (Name or Description)
    if search:
        query = query.where(
            (Product.name.ilike(f"%{search}%")) |
            (Product.description.ilike(f"%{search}%"))
        )

    # 4. Apply Price Sorting
    if sort == "price_asc":
        query = query.order_by(Product.price.asc())
    elif sort == "price_desc":
        query = query.order_by(Product.price.desc())
    else:
        # Default sort by newest created
        query = query.order_by(Product.created_at.desc())

    # 5. Apply Pagination (Limit & Offset Math)
    # Page 1 -> Offset = (1 - 1) * 10 = 0 (Skip 0 items)
    # Page 2 -> Offset = (2 - 1) * 10 = 10 (Skip first 10 items)
    offset_value = (page - 1) * limit
    query = query.offset(offset_value).limit(limit)

    # 6. Execute Query
    result = await db.execute(query)
    return result.scalars().all()