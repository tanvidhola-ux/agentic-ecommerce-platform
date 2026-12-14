# app/orders/router.py
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from app.core.database import get_db_session
from app.auth.security import oauth2_scheme, verify_access_token
from app.auth.models import User
from app.catalog.models import Product
from app.orders.models import Cart, CartItem
from app.orders.schemas import CartItemCreate, CartOut, CartItemOut

router = APIRouter(prefix="/orders", tags=["Shopping Cart & Orders"])

# --- HELPERS: VERIFY USER ---
async def get_current_user_from_db(
    token: str = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db_session)
) -> User:
    """Security dependency to fetch the currently authenticated user."""
    payload = verify_access_token(token)
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session. Please log in."
        )
    email = payload.get("sub")
    query = select(User).where(User.email == email)
    result = await db.execute(query)
    user = result.scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")
    return user


# --- CART ENDPOINTS ---

@router.get("/cart", response_model=CartOut)
async def view_cart(
    user: User = Depends(get_current_user_from_db),
    db: AsyncSession = Depends(get_db_session)
):
    """Retrieves the authenticated user's persistent shopping cart."""
    # Load cart and automatically join its items and linked products in a single optimized query
    query = select(Cart).where(Cart.user_id == user.id).options(
        selectinload(Cart.items).selectinload(CartItem.product)
    )
    result = await db.execute(query)
    cart = result.scalars().first()
    
    # If the user has no cart row yet, create one dynamically on-the-fly!
    if not cart:
        cart = Cart(user_id=user.id)
        db.add(cart)
        await db.commit()
        await db.refresh(cart)
        # Re-query to load empty relationships
        result = await db.execute(select(Cart).where(Cart.id == cart.id).options(selectinload(Cart.items)))
        cart = result.scalars().first()
        
    return CartOut.from_orm_custom(cart)


@router.post("/cart/items", response_model=CartOut)
async def add_item_to_cart(
    item_data: CartItemCreate,
    user: User = Depends(get_current_user_from_db),
    db: AsyncSession = Depends(get_db_session)
):
    """
    Adds a product to the user's shopping cart.
    Automatically handles incrementing quantity if the item already exists.
    """
    # 1. Verify product exists and check stock limits
    prod_query = select(Product).where(Product.id == item_data.product_id)
    prod_result = await db.execute(prod_query)
    product = prod_result.scalars().first()
    if not product or not product.is_available:
        raise HTTPException(status_code=404, detail="Product not found or unavailable.")
    
    # 2. Get or create user's cart
    cart_query = select(Cart).where(Cart.user_id == user.id).options(
        selectinload(Cart.items).selectinload(CartItem.product)
    )
    cart_result = await db.execute(cart_query)
    cart = cart_result.scalars().first()
    if not cart:
        cart = Cart(user_id=user.id)
        db.add(cart)
        await db.commit()
        await db.refresh(cart)
    
    # 3. Check if product is already in the cart
    existing_item = None
    for item in cart.items:
        if item.product_id == product.id:
            existing_item = item
            break
            
    # 4. Enforce stock limit check!
    requested_qty = item_data.quantity
    if existing_item:
        requested_qty += existing_item.quantity
        
    if requested_qty > product.stock:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Only {product.stock} items available in stock. You requested {requested_qty}."
        )
        
    # 5. Save or update CartItem
    if existing_item:
        existing_item.quantity = requested_qty
    else:
        new_item = CartItem(
            cart_id=cart.id,
            product_id=product.id,
            quantity=item_data.quantity
        )
        db.add(new_item)
        
    await db.commit()
    
    # Refresh to reload complete structures
    query = select(Cart).where(Cart.id == cart.id).options(
        selectinload(Cart.items).selectinload(CartItem.product)
    )
    result = await db.execute(query)
    cart = result.scalars().first()
    
    return CartOut.from_orm_custom(cart)
