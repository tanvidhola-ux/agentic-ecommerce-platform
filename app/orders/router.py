# app/orders/router.py
from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from typing import List, Optional

from app.core.database import get_db_session
from app.auth.security import verify_access_token
from app.auth.models import User
from app.auth.entities import UserEntity
from app.orders.service import OrderService
from app.orders.schemas import (
    CartItemCreate,
    CartOut,
    CheckoutPreviewOut,
    OrderCreate,
    OrderOut,
    OrderStatusUpdate,
)
from app.core.dependencies import get_current_user, get_order_service, oauth2_scheme, require_admin

router = APIRouter(prefix="/orders", tags=["Shopping Cart & Orders"])


async def get_current_user_from_db(
    token: str = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db_session),
) -> User:
    payload = verify_access_token(token)
    if not payload:
        raise HTTPException(status_code=401, detail="Invalid or expired session.")
    result = await db.execute(select(User).where(User.email == payload.get("sub")))
    user = result.scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")
    return user


@router.get("/cart", response_model=CartOut)
async def view_cart(
    user: User = Depends(get_current_user_from_db),
    service: OrderService = Depends(get_order_service),
):
    return await service.get_cart(user.id)


@router.post("/cart/items", response_model=CartOut)
async def add_item_to_cart(
    item_data: CartItemCreate,
    user: User = Depends(get_current_user_from_db),
    service: OrderService = Depends(get_order_service),
):
    return await service.add_to_cart(user.id, item_data.product_id, item_data.quantity)



@router.put("/cart/items/{item_id}", response_model=CartOut)
async def update_cart_item_quantity(
    item_id: int,
    new_quantity: int,
    user: User = Depends(get_current_user_from_db),
    service: OrderService = Depends(get_order_service),
):
    return await service.update_cart_item(item_id, user.id, new_quantity)


@router.delete("/cart/items/{item_id}", response_model=CartOut)
async def remove_item_from_cart(
    item_id: int,
    user: User = Depends(get_current_user_from_db),
    service: OrderService = Depends(get_order_service),
):
    return await service.remove_cart_item(item_id, user.id)


@router.post("/checkout", response_model=OrderOut, status_code=status.HTTP_201_CREATED)
async def checkout_cart(
    order_data: OrderCreate,
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key"),
    user: UserEntity = Depends(get_current_user),
    service: OrderService = Depends(get_order_service),
):
    return await service.checkout(
        user_id=user.id,
        user_email=user.email,
        address_id=order_data.address_id,
        payment_method=order_data.payment_method,
        coupon_code=order_data.coupon_code,
        idempotency_key=idempotency_key,
    )


@router.post("/checkout/preview", response_model=CheckoutPreviewOut)
async def preview_checkout(
    coupon_code: Optional[str] = None,
    user: UserEntity = Depends(get_current_user),
    service: OrderService = Depends(get_order_service),
):
    return await service.preview_checkout(user.id, coupon_code)


@router.get("/history", response_model=List[OrderOut])
async def get_order_history(
    user: User = Depends(get_current_user_from_db),
    service: OrderService = Depends(get_order_service),
):
    return await service.get_order_history(user.id)


@router.get("/history/{order_tracking_id}", response_model=OrderOut)
async def get_order_by_tracking_id(
    order_tracking_id: str,
    user: User = Depends(get_current_user_from_db),
    service: OrderService = Depends(get_order_service),
):
    return await service.get_order_details(order_tracking_id, user.id)


@router.post("/history/{order_tracking_id}/cancel", response_model=OrderOut)
async def cancel_order(
    order_tracking_id: str,
    user: User = Depends(get_current_user_from_db),
    service: OrderService = Depends(get_order_service),
):
    return await service.cancel_order(order_tracking_id, user.id, user.email)


@router.patch("/admin/{order_tracking_id}/status", response_model=OrderOut)
async def update_order_status(
    order_tracking_id: str,
    status_data: OrderStatusUpdate,
    admin: UserEntity = Depends(require_admin),
    service: OrderService = Depends(get_order_service),
):
    return await service.advance_order_status(order_tracking_id, status_data.new_status)
