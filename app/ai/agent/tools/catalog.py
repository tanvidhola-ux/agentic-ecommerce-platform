"""Read-only adapters over existing catalog and search services."""
from pydantic import BaseModel, ConfigDict, Field

from langchain.tools import tool, ToolRuntime
from app.ai.agent.context import runtime_schema
from app.ai.retrieval.products.common import product_context
from app.ai.retrieval.products.factory import get_product_retriever
from app.ai.schemas import ProductSearchRequest


class StockArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    product_id: int = Field(gt=0, description="Known product ID")


@tool(args_schema=runtime_schema(ProductSearchRequest))
async def search_products(runtime: ToolRuntime, **arguments) -> dict:
    """Search live products by type, brand, category, budget and attributes. Results are ranked candidates, not exhaustive."""
    request = ProductSearchRequest(**arguments)
    hits = await get_product_retriever(runtime.context.catalog).search(request)
    return {"products": product_context(hits)}


@tool(args_schema=runtime_schema(StockArguments))
async def get_product_stock(product_id: int, runtime: ToolRuntime) -> dict:
    """Get current stock and availability for a known product ID. Never invent IDs."""
    product = await runtime.context.catalog.get_product_details_by_id(product_id)
    return {"product_id": product.id, "name": product.name,
            "stock": product.stock, "is_available": product.is_available,
            "in_stock": product.is_in_stock()}
