"""Read-only adapters over existing catalog and search services."""
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.ai.agent.tools.base import Tool
from app.ai.agent.tools.registry import ToolRegistry
from app.ai.retrieval.products.hybrid import HybridSearchService
from app.ai.schemas import SemanticSearchRequest
from app.ai.llm.prompts import PRODUCT_ATTRIBUTE_RULES
from app.catalog.filters import AttributeFilters
from app.catalog.service import CatalogService


class StockArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    product_id: int = Field(gt=0, description="Known product ID")


class SearchArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)

    query: str = Field(
    min_length=1,
    max_length=1000,
    description="Product type and intended use. "
                "Extract brand and price into separate filters."        
            )

    brand: str | None = Field(
    default=None,
    min_length=1,
    max_length=100,
    description="Brand explicitly requested by the customer, "
                "such as HP, Dell or Samsung."
            )

    max_price: float | None = Field(sdefault=None,
    gt=0,
    allow_inf_nan=False,
    description="Maximum price explicitly specified by the customer."
            )
    category_slug: str | None = Field(default=None, min_length=1, max_length=100)
    min_price: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    in_stock_only: bool = True
    limit: int = Field(default=5, ge=1, le=5)
    attributes: AttributeFilters = Field(default_factory=dict, description=PRODUCT_ATTRIBUTE_RULES)

    @model_validator(mode="after")
    def check_price_range(self):
        if self.min_price is not None and self.max_price is not None:
            if self.min_price > self.max_price:
                raise ValueError("min_price cannot exceed max_price")
        return self


class CatalogTools:
    def __init__(self, catalog: CatalogService):
        self.catalog = catalog
        self.search_service = HybridSearchService(catalog)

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
        request = SemanticSearchRequest(**arguments)
        hits = await self.search_service.search(request)
        return {
            "products": [
                hit.model_dump(
                    mode="json",
                    include={"id", "name", "brand", "price", "stock",
                             "description", "attributes", "is_available"},
                )
                for hit in hits
            ]
        }


def build_catalog_registry(catalog: CatalogService) -> ToolRegistry:
    handlers = CatalogTools(catalog)
    registry = ToolRegistry()
    registry.register(Tool(
        name="search_products",
        description="Search the live catalog by product description, brand, category and budget. "
                    "Use this to discover product IDs. Results are ranked candidates, not exhaustive. "
                    + PRODUCT_ATTRIBUTE_RULES,
        arguments=SearchArguments,
        handler=handlers.search_products,
    ))
    registry.register(Tool(
        name="get_product_stock",
        description="Get current stock and availability for a known product ID. Never invent IDs.",
        arguments=StockArguments,
        handler=handlers.get_product_stock,
    ))
    return registry
