"""Read-only adapters over existing catalog and search services."""
from pydantic import BaseModel, ConfigDict, Field

from app.ai.agent.tools.base import Tool
from app.ai.agent.tools.registry import ToolRegistry
from app.ai.retrieval.products.common import product_context
from app.ai.retrieval.products.factory import get_product_retriever
from app.ai.schemas import ProductSearchRequest
from app.catalog.service import CatalogService


class StockArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    product_id: int = Field(gt=0, description="Known product ID")


class CatalogTools:
    def __init__(self, catalog: CatalogService):
        self.catalog = catalog
        self.search_service = get_product_retriever(catalog)

    async def get_product_stock(self, product_id: int) -> dict:
        product = await self.catalog.get_product_details_by_id(product_id)
        return {
            "product_id": product.id,
            "name": product.name,
            "stock": product.stock,
            "is_available": product.is_available,
            "in_stock": product.is_in_stock(),
        }

    async def search_products(self, **arguments) -> dict:
        request = ProductSearchRequest(**arguments)
        hits = await self.search_service.search(request)
        return {"products": product_context(hits)}


def build_catalog_registry(catalog: CatalogService) -> ToolRegistry:
    handlers = CatalogTools(catalog)
    registry = ToolRegistry()
    registry.register(Tool(
        name="search_products",
        description="Search the live catalog by product description, brand, category and budget. "
                    "Use this to discover product IDs. Results are ranked candidates, not exhaustive.",
        arguments=ProductSearchRequest,
        handler=handlers.search_products,
    ))
    registry.register(Tool(
        name="get_product_stock",
        description="Get current stock and availability for a known product ID. Never invent IDs.",
        arguments=StockArguments,
        handler=handlers.get_product_stock,
    ))
    return registry
