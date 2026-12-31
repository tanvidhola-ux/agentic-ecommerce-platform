# app/catalog/router.py
import logging
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import TypeAdapter, ValidationError
from typing import List, Optional
from app.ai.schemas import SemanticSearchHit, SemanticSearchRequest
from app.ai.retrieval.products.semantic import SemanticSearchService
from app.catalog.schemas import (
    CategoryCreate, CategoryOut, CategoryDetailOut,
    ProductCreate, ProductOut, ProductDetailOut, ProductUpdate
)
from app.catalog.service import CatalogService
from app.catalog.filters import AttributeFilters
from app.auth.entities import UserEntity
from app.core.dependencies import get_catalog_service, require_admin
from app.ai.retrieval.products.hybrid import HybridSearchService
from app.ai.schemas import HybridSearchHit
from app.ai.retrieval.products.reranked import RerankedSearchService
from app.ai.schemas import RerankedSearchHit

router = APIRouter(prefix="/catalog", tags=["Product Catalog"])


def parse_attribute_filters(
    attributes: str | None = Query(
        None, max_length=4000,
        description='JSON object of exact attribute filters, e.g. {"Size":"M","Color":"Navy"}',
    ),
) -> dict[str, str]:
    if attributes is None:
        return {}
    try:
        return TypeAdapter(AttributeFilters).validate_json(attributes)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail="attributes must be a JSON object of non-empty string keys and values (maximum 10).") from exc


@router.post("/categories", response_model=CategoryOut, status_code=status.HTTP_201_CREATED)
async def create_category(
    category_data: CategoryCreate,
    admin: UserEntity = Depends(require_admin),
    service: CatalogService = Depends(get_catalog_service)
):
    return await service.create_category(category_data)

@router.get("/categories", response_model=List[CategoryOut])
async def list_categories(service: CatalogService = Depends(get_catalog_service)):
    return await service.list_categories()

@router.get("/categories/{slug}", response_model=CategoryDetailOut)
async def get_category_details(
    slug: str,
    service: CatalogService = Depends(get_catalog_service)
):
    return await service.get_category_details(slug)

@router.post("/products", response_model=ProductOut, status_code=status.HTTP_201_CREATED)
async def create_product(
    product_data: ProductCreate,
    admin: UserEntity = Depends(require_admin),
    service: CatalogService = Depends(get_catalog_service)
):
    return await service.create_product(product_data)

@router.get("/products", response_model=List[ProductOut])
async def list_products(
    category_slug: Optional[str] = None,
    search: Optional[str] = None,
    brand: Optional[str] = None,
    min_price: Optional[float] = None,
    max_price: Optional[float] = None,
    in_stock_only: bool = False,
    attr_key: Optional[str] = None,
    attr_value: Optional[str] = None,
    sort: Optional[str] = None,
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1),
    attribute_filters: dict[str, str] = Depends(parse_attribute_filters),
    service: CatalogService = Depends(get_catalog_service)
):
    return await service.list_products(
        category_slug=category_slug,
        search=search,
        brand=brand,
        min_price=min_price,
        max_price=max_price,
        in_stock_only=in_stock_only,
        attributes=attribute_filters,
        attr_key=attr_key,
        attr_value=attr_value,
        sort=sort,
        page=page,
        limit=limit,
    )

@router.put("/products/{product_id}", response_model=ProductOut)
async def update_product(
    product_id: int,
    product_data: ProductUpdate,
    admin: UserEntity = Depends(require_admin),
    service: CatalogService = Depends(get_catalog_service),
):
    return await service.update_product(product_id, product_data)


@router.delete("/products/{product_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_product(
    product_id: int,
    admin: UserEntity = Depends(require_admin),
    service: CatalogService = Depends(get_catalog_service),
):
    await service.delete_product(product_id)


@router.get("/products/{slug}", response_model=ProductDetailOut)
async def get_product_details(
    slug: str,
    service: CatalogService = Depends(get_catalog_service)
):
    return await service.get_product_details(slug)

@router.get("/semantic-search", response_model=List[SemanticSearchHit])
async def semantic_search(
    q: str = Query(..., min_length=1, max_length=1000),
    max_price: Optional[float] = Query(None, gt=0),
    min_price: Optional[float] = Query(None, ge=0),
    limit: int = Query(5, ge=1, le=50),
    brand: Optional[str] = None,
    category_slug: Optional[str] = None,
    in_stock_only: bool = True,
    min_score: Optional[float] = Query(None, ge=-1, le=1),
    attribute_filters: dict[str, str] = Depends(parse_attribute_filters),
    service: CatalogService = Depends(get_catalog_service),
):
    try:
        request = SemanticSearchRequest(
            query=q, max_price=max_price, min_price=min_price, limit=limit,
            brand=brand, category_slug=category_slug, in_stock_only=in_stock_only,
            min_score=min_score, attributes=attribute_filters,
        )
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors(include_context=False, include_url=False)) from exc

    try:
        return await SemanticSearchService(service).search(request)
    except Exception:
        logging.getLogger(__name__).exception("Semantic search failed")
        raise HTTPException(status_code=503, detail="Semantic search unavailable. Check the index.")

@router.get(
    "/hybrid-search",
    response_model=list[HybridSearchHit]
)
async def hybrid_search(
    q: str = Query(..., min_length=1, max_length=1000),
    max_price: float | None = Query(None, gt=0),
    min_price: float | None = Query(None, ge=0),
    category_slug: str | None = None,
    brand: str | None = None,
    in_stock_only: bool = True,
    limit: int = Query(5, ge=1, le=50),
    attribute_filters: dict[str, str] = Depends(parse_attribute_filters),
    service: CatalogService = Depends(get_catalog_service)
):

    try:
        request = SemanticSearchRequest(
            query=q,
            category_slug=category_slug,
            brand=brand,
            min_price=min_price,
            max_price=max_price,
            in_stock_only=in_stock_only,
            attributes=attribute_filters,
            limit=limit
        )
    except ValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail=exc.errors(
                include_context=False,
                include_url=False
            )
        ) from exc

    hybrid_service = HybridSearchService(service)

    try:
        return await hybrid_service.search(request)

    except Exception:
        logging.getLogger(__name__).exception(
            "Hybrid search failed"
        )
        raise HTTPException(
            status_code=503,
            detail="Hybrid search unavailable"
        )

@router.get(
    "/reranked-search",
    response_model=List[RerankedSearchHit]
)
async def reranked_search(
    q: str = Query(..., min_length=1, max_length=1000),
    max_price: Optional[float] = Query(None, gt=0),
    min_price: Optional[float] = Query(None, ge=0),
    limit: int = Query(5, ge=1, le=50),
    brand: Optional[str] = None,
    category_slug: Optional[str] = None,
    in_stock_only: bool = True,
    attribute_filters: dict[str, str] = Depends(parse_attribute_filters),

    service: CatalogService = Depends(
        get_catalog_service
    )
):

    try:
        request = SemanticSearchRequest(
            query=q,
            max_price=max_price,
            min_price=min_price,
            limit=limit,
            brand=brand,
            category_slug=category_slug,
            in_stock_only=in_stock_only,
            attributes=attribute_filters
        )

    except ValidationError as exc:

        raise HTTPException(
            status_code=422,
            detail=exc.errors(
                include_context=False,
                include_url=False
            )
        ) from exc

    try:
        return await RerankedSearchService(
            service
        ).search(request)

    except Exception:

        logging.getLogger(__name__).exception(
            "Reranked search failed"
        )

        raise HTTPException(
            status_code=503,
            detail="Reranked search unavailable"
        )