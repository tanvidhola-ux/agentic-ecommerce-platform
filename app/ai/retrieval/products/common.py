"""Common product search filtering and LLM context projection."""
from app.ai.schemas import ProductSearchRequest
from app.catalog.schemas import ProductOut
from app.catalog.service import CatalogService


async def eligible_products(catalog: CatalogService, request: ProductSearchRequest):
    """SQL is authoritative for current price, stock and other hard filters."""
    products = await catalog.list_products(
        category_slug=request.category_slug,
        brand=request.brand,
        min_price=request.min_price,
        max_price=request.max_price,
        in_stock_only=request.in_stock_only,
        attributes=request.attributes,
        limit=None,
    )
    return {p.id: p for p in products if p.id is not None and p.is_available}


def product_context(products: list[ProductOut]) -> list[dict]:
    """Only fields needed for shopping answers, not ranking diagnostics."""
    return [
        product.model_dump(
            mode="json",
            include={"id", "name", "brand", "price", "stock",
                     "description", "attributes", "is_available"},
        )
        for product in products
    ]
