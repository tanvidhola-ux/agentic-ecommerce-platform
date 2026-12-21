# app/orders/router.py
from fastapi import APIRouter, Depends, Header, status
from typing import List, Optional

from app.auth.entities import UserEntity
from app.orders.service import OrderService
from app.orders.schemas import (
    CartItemCreate,
    CartOut,
    OrderCreate,
    OrderOut,
    OrderStatusUpdate,
)
from app.core.dependencies import get_current_user, get_order_service, require_admin

router = APIRouter(prefix="/orders", tags=["Shopping Cart & Orders"])


@router.get("/cart", response_model=CartOut)
async def view_cart(
    user: UserEntity = Depends(get_current_user),
    service: OrderService = Depends(get_order_service),
):
    return await service.get_cart(user.id)


@router.post("/cart/items", response_model=CartOut)
async def add_item_to_cart(
    item_data: CartItemCreate,
    user: UserEntity = Depends(get_current_user),
    service: OrderService = Depends(get_order_service),
):
    return await service.add_to_cart(user.id, item_data.product_id, item_data.quantity)



@router.put("/cart/items/{item_id}", response_model=CartOut)
async def update_cart_item_quantity(
    item_id: int,
    new_quantity: int,
    user: UserEntity = Depends(get_current_user),
    service: OrderService = Depends(get_order_service),
):
    return await service.update_cart_item(item_id, user.id, new_quantity)


@router.delete("/cart/items/{item_id}", response_model=CartOut)
async def remove_item_from_cart(
    item_id: int,
    user: UserEntity = Depends(get_current_user),
    service: OrderService = Depends(get_order_service),
):
    return await service.remove_cart_item(item_id, user.id)


@router.post("/checkout", response_model=OrderOut, status_code=status.HTTP_201_CREATED)
async def checkout_cart(
    order_data: OrderCreate,
    idempotency_key: str = Header(
        ..., alias="Idempotency-Key", min_length=1, max_length=100
    ),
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


@router.get("/history", response_model=List[OrderOut])
async def get_order_history(
    user: UserEntity = Depends(get_current_user),
    service: OrderService = Depends(get_order_service),
):
    return await service.get_order_history(user.id)


@router.get("/history/{order_tracking_id}", response_model=OrderOut)
async def get_order_by_tracking_id(
    order_tracking_id: str,
    user: UserEntity = Depends(get_current_user),
    service: OrderService = Depends(get_order_service),
):
    return await service.get_order_details(order_tracking_id, user.id)


@router.post("/history/{order_tracking_id}/cancel", response_model=OrderOut)
async def cancel_order(
    order_tracking_id: str,
    user: UserEntity = Depends(get_current_user),
    service: OrderService = Depends(get_order_service),
):
    return await service.cancel_order(order_tracking_id, user.id)


@router.patch("/admin/{order_tracking_id}/status", response_model=OrderOut)
async def update_order_status(
    order_tracking_id: str,
    status_data: OrderStatusUpdate,
    admin: UserEntity = Depends(require_admin),
    service: OrderService = Depends(get_order_service),
):
    return await service.advance_order_status(order_tracking_id, status_data.new_status)
