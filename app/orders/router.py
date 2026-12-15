# app/orders/router.py
import uuid
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from app.core.database import get_db_session
from app.auth.security import oauth2_scheme, verify_access_token
from app.auth.models import User, UserAddress
from app.catalog.models import Product
from app.orders.models import Cart, CartItem, Order, OrderItem
from app.orders.schemas import CartItemCreate, CartOut, CartItemOut, OrderCreate, OrderOut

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

# app/orders/router.py (Append to the bottom of the file)

@router.put("/cart/items/{item_id}", response_model=CartOut)
async def update_cart_item_quantity(
    item_id: int,
    new_quantity: int,  # Pass as a query parameter: ?new_quantity=2
    user: User = Depends(get_current_user_from_db),
    db: AsyncSession = Depends(get_db_session)
):
    """
    Updates the quantity of a specific item inside the user's cart.
    If the new quantity is set to 0, it automatically deletes the item.
    """
    # 1. Fetch the cart item and pre-load its parent cart to check ownership
    query = select(CartItem).where(CartItem.id == item_id).options(
        selectinload(CartItem.cart),
        selectinload(CartItem.product)
    )
    result = await db.execute(query)
    cart_item = result.scalars().first()
    
    if not cart_item:
        raise HTTPException(status_code=404, detail="Cart item not found.")
        
    # 2. Security Check: Verify that the user owns this cart item!
    if cart_item.cart.user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to modify this item."
        )
        
    # 3. If quantity is 0 or less, delete the item entirely
    if new_quantity <= 0:
        await db.delete(cart_item)
    else:
        # 4. Enforce stock limit validation on the update!
        if new_quantity > cart_item.product.stock:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Only {cart_item.product.stock} items available in stock."
            )
        cart_item.quantity = new_quantity
        
    await db.commit()
    
    # 5. Return the updated cart
    cart_query = select(Cart).where(Cart.user_id == user.id).options(
        selectinload(Cart.items).selectinload(CartItem.product)
    )
    cart_result = await db.execute(cart_query)
    cart = cart_result.scalars().first()
    return CartOut.from_orm_custom(cart)


@router.delete("/cart/items/{item_id}", response_model=CartOut)
async def remove_item_from_cart(
    item_id: int,
    user: User = Depends(get_current_user_from_db),
    db: AsyncSession = Depends(get_db_session)
):
    """
    Deletes an item entirely from the user's shopping cart.
    """
    # 1. Fetch the cart item and check ownership
    query = select(CartItem).where(CartItem.id == item_id).options(
        selectinload(CartItem.cart)
    )
    result = await db.execute(query)
    cart_item = result.scalars().first()
    
    if not cart_item:
        raise HTTPException(status_code=404, detail="Cart item not found.")
        
    # 2. Security Check: Verify ownership!
    if cart_item.cart.user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to delete this item."
        )
        
    # 3. Delete from database
    await db.delete(cart_item)
    await db.commit()
    
    # 4. Return the updated cart
    cart_query = select(Cart).where(Cart.user_id == user.id).options(
        selectinload(Cart.items).selectinload(CartItem.product)
    )
    cart_result = await db.execute(cart_query)
    cart = cart_result.scalars().first()
    return CartOut.from_orm_custom(cart)

@router.post("/checkout", response_model=OrderOut, status_code=status.HTTP_201_CREATED)
async def checkout_cart(
    order_data: OrderCreate,
    user: User = Depends(get_current_user_from_db),
    db: AsyncSession = Depends(get_db_session)
):
    """
    Handles end-to-end checkout:
    1. Verifies cart is not empty.
    2. Validates the shipping address.
    3. Reserves stock and decrements inventory.
    4. Snapshots prices and saves the Order & OrderItems.
    5. Clears the shopping cart in a single transaction.
    """
    # 1. Fetch user's cart and pre-load items & products
    cart_query = select(Cart).where(Cart.user_id == user.id).options(
        selectinload(Cart.items).selectinload(CartItem.product)
    )
    cart_res = await db.execute(cart_query)
    cart = cart_res.scalars().first()

    if not cart or len(cart.items) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Your shopping cart is empty."
        )

    # 2. Validate and fetch the shipping address
    addr_query = select(UserAddress).where(UserAddress.id == order_data.address_id, UserAddress.user_id == user.id)
    addr_res = await db.execute(addr_query)
    address = addr_res.scalars().first()

    if not address:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Selected shipping address not found in your address book."
        )

    formatted_address = (
        f"{address.full_name}, {address.street_address}, "
        f"{address.city}, {address.state} - {address.postal_code}, {address.country}"
    )

    # 3. Transactional Validation: Check and decrement stock for ALL products
    order_subtotal = 0.0
    order_items_to_create = []

    for cart_item in cart.items:
        product = cart_item.product

        # Check stock limits
        if cart_item.quantity > product.stock:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Product '{product.name}' went out of stock! Only {product.stock} units available."
            )

        # Decrement Stock atomically
        product.stock = product.stock - cart_item.quantity

        # Calculate subtotal contribution
        order_subtotal += product.price * cart_item.quantity

        # Prepare OrderItem database record (Snapshotting price!)
        order_item = OrderItem(
            product_id=product.id,
            quantity=cart_item.quantity,
            price_at_purchase=product.price
        )
        order_items_to_create.append(order_item)

    # 4. Generate a unique public Order Tracking ID
    unique_order_id = f"ORD-2026-{str(uuid.uuid4())[:8].upper()}"

    # 5. Create the Master Order
    # If mock payment is selected, randomize status
    payment_status = "Paid" if order_data.payment_method == "Mock Online" else "Pending"

    new_order = Order(
        order_id=unique_order_id,
        user_id=user.id,
        shipping_address=formatted_address,
        payment_method=order_data.payment_method,
        payment_status=payment_status,
        order_status="Processing",
        total_price=round(order_subtotal, 2),
        items=order_items_to_create
    )
    db.add(new_order)

    # 6. Clear the shopping cart items!
    for cart_item in cart.items:
        await db.delete(cart_item)

    # 7. Commit everything in a single, safe transaction!
    await db.commit()
    await db.refresh(new_order)

    # Re-query order to populate nested fields for response validation
    final_query = select(Order).where(Order.id == new_order.id).options(
        selectinload(Order.items).selectinload(OrderItem.product)
    )
    final_res = await db.execute(final_query)
    return final_res.scalars().first()

@router.get("/history", response_model=list[OrderOut])
async def get_order_history(
    user: User = Depends(get_current_user_from_db),
    db: AsyncSession = Depends(get_db_session)
):
    """
    Retrieves the authenticated user's complete past order history,
    sorted by newest first.
    """
    query = select(Order).where(Order.user_id == user.id).options(
        selectinload(Order.items).selectinload(OrderItem.product)
    ).order_by(Order.created_at.desc())

    result = await db.execute(query)
    return result.scalars().all()

@router.get("/history/{order_tracking_id}", response_model=OrderOut)
async def get_order_by_tracking_id(
    order_tracking_id: str,
    user: User = Depends(get_current_user_from_db),
    db: AsyncSession = Depends(get_db_session)
):
    """
    Retrieves details for a specific order using its public tracking ID (e.g., ORD-2026-X8F2B).
    Guarantees that users cannot spy on other users' orders.
    """
    query = select(Order).where(
        Order.order_id == order_tracking_id,
        Order.user_id == user.id
    ).options(
        selectinload(Order.items).selectinload(OrderItem.product)
    )
    result = await db.execute(query)
    order = result.scalars().first()

    if not order:
        raise HTTPException(status_code=404, detail="Order not found.")

    return order

@router.post("/history/{order_tracking_id}/cancel", response_model=OrderOut)
async def cancel_order(
    order_tracking_id: str,
    user: User = Depends(get_current_user_from_db),
    db: AsyncSession = Depends(get_db_session)
):
    """
    Cancels an order and automatically restocks inventory in our catalog.
    Only allows cancellation if the order is still in 'Processing' or 'Pending' state.
    """
    # 1. Fetch order and pre-load items & products
    query = select(Order).where(
        Order.order_id == order_tracking_id,
        Order.user_id == user.id
    ).options(
        selectinload(Order.items).selectinload(OrderItem.product)
    )
    result = await db.execute(query)
    order = result.scalars().first()

    if not order:
        raise HTTPException(status_code=404, detail="Order not found.")

    # 2. State Machine Rule: Disallow cancellation if already shipped or delivered
    if order.order_status in ["Shipped", "Delivered"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot cancel order. It has already been marked as '{order.order_status}'."
        )

    if order.order_status == "Cancelled":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Order is already cancelled."
        )

    ## 3. Restock inventory for each purchased product!
    for order_item in order.items:
        product = order_item.product
        if product:
            product.stock += order_item.quantity
            if not product.is_available and product.stock > 0:
                product.is_available = True

    # 4. 🌟 NEW: THE REFUND ENGINE
    # If the user paid online, we must reverse the payment through our gateway!
    if order.payment_status == "Paid":
        # In a real production system, you would make an async network call here:
        # response = await httpx.post("https://api.stripe.com/v1/refunds", ...)
        # For our mock environment, we simulate a successful gateway refund:
        mock_refund_id = f"REF-{str(uuid.uuid4())[:8].upper()}"
        print(f"💰 [Payment Gateway] Successfully refunded ${order.total_price} for Order {order.order_id}. Refund ID: {mock_refund_id}")

        # Update our database ledger state
        order.payment_status = "Refunded"
    else:
        # For Cash on Delivery or unpaid orders, we simply mark the payment as Cancelled
        order.payment_status = "Cancelled"

    # 5. Update overall order status
    order.order_status = "Cancelled"

    # 6. Commit everything in a single, safe transaction!
    await db.commit()
    await db.refresh(order)

    return order