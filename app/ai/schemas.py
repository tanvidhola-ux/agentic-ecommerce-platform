from pydantic import BaseModel, ConfigDict, Field, model_validator
from app.catalog.schemas import ProductOut


class SemanticSearchRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    query: str = Field(min_length=1, max_length=1000)
    category_slug: str | None = None
    brand: str | None = None
    min_price: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    max_price: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    in_stock_only: bool = True
    limit: int = Field(default=5, ge=1, le=50)
    min_score: float | None = Field(default=None, ge=-1, le=1)

    @model_validator(mode="after")
    def valid_price_range(self):
        if self.min_price is not None and self.max_price is not None:
            if self.min_price > self.max_price:
                raise ValueError("min_price must not exceed max_price")
        return self


class SemanticSearchHit(ProductOut):
    score: float


class ChatRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    message: str = Field(min_length=1, max_length=8000)

class HybridSearchHit(ProductOut):
    rrf_score: float
    semantic_rank: int | None = None
    keyword_rank: int | None = None
