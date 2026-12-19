# app/discounts/router.py
from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List
from app.discounts.schemas import DiscountCreate, DiscountOut
from app.discounts.service import DiscountService
from app.core.dependencies import get_discount_service

router = APIRouter(prefix="/discounts", tags=["Discounts & Offers"])


@router.post("/", response_model=DiscountOut, status_code=status.HTTP_201_CREATED)
async def create_discount(
    data: DiscountCreate,
    service: DiscountService = Depends(get_discount_service)
):
    return await service.create_discount(data)


@router.get("/", response_model=List[DiscountOut])
async def list_active_discounts(
    service: DiscountService = Depends(get_discount_service)
):
    return await service.list_active_discounts()
