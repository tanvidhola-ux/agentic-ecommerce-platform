# app/discounts/router.py
from fastapi import APIRouter, Depends, status
from typing import List
from app.discounts.schemas import DiscountCreate, DiscountOut
from app.discounts.service import DiscountService
from app.auth.entities import UserEntity
from app.core.dependencies import get_discount_service, require_admin

router = APIRouter(prefix="/discounts", tags=["Discounts & Offers"])


@router.post("/", response_model=DiscountOut, status_code=status.HTTP_201_CREATED)
async def create_discount(
    data: DiscountCreate,
    admin: UserEntity = Depends(require_admin),
    service: DiscountService = Depends(get_discount_service)
):
    return await service.create_discount(data)


@router.get("/", response_model=List[DiscountOut])
async def list_active_discounts(
    service: DiscountService = Depends(get_discount_service)
):
    return await service.list_active_discounts()
