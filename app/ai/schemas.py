from pydantic import BaseModel, ConfigDict, Field, model_validator
from app.catalog.schemas import ProductOut
from app.catalog.filters import AttributeFilters
from typing import Annotated, Literal


class ProductSearchRequest(BaseModel):
    """Common parameters for all product search entry points."""

    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)

    # Keep the existing public RAG response key q; internal/LLM schemas use query.
    query: str = Field(
        min_length=1, max_length=1000, serialization_alias="q",
        description="Product type and intended use. Extract explicit filters separately.",
    )
    category_slug: str | None = Field(
        default=None, min_length=1, max_length=100,
        description="Known catalog category slug, if explicitly specified.",
    )
    brand: str | None = Field(
        default=None, min_length=1, max_length=100,
        description="Brand required by the customer, such as HP, Dell or Samsung.",
    )
    min_price: float | None = Field(
        default=None, ge=0, allow_inf_nan=False, description="Explicit minimum price in INR.",
    )
    max_price: float | None = Field(
        default=None, gt=0, allow_inf_nan=False, description="Explicit maximum price in INR.",
    )
    in_stock_only: bool = True
    attributes: AttributeFilters = Field(
        default_factory=dict,
        description="Required attribute names and string values. All must match.",
    )
    limit: int = Field(default=5, ge=1, le=50)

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

class RerankedSearchHit(HybridSearchHit):
    reranker_score: float
    hybrid_rank: int

class RAGResponse(BaseModel):

    answer: str

    search_parameters: ProductSearchRequest

    products: list[RerankedSearchHit | HybridSearchHit]

class DocumentSource(BaseModel):

    citation_id: str
    source: str
    section: str
    text: str
    score: float
    reranker_score: float | None = None
    rrf_score: float | None = None
    retrieval_query: str | None = None


RetrievalStrategy = Literal["direct", "decomposition", "multi_query", "hyde"]


class DocumentRetrievalTrace(BaseModel):
    strategy: RetrievalStrategy
    search_queries: list[str] = Field(default_factory=list)
    reason: str


class DocumentRAGDiagnostics(BaseModel):
    evidence_status: Literal["disabled", "not_run", "sufficient", "partial", "insufficient", "error"] = "not_run"
    correction_queries: list[str] = Field(default_factory=list)
    verification_status: Literal["disabled", "not_run", "passed", "failed", "error", "invalid_citations"] = "not_run"
    regeneration_attempts: int = 0
    outcome: Literal["answered", "insufficient_evidence", "verification_failed"] = "answered"


class DocumentRAGResponse(BaseModel):

    answer: str
    sources: list[DocumentSource]
    retrieval: DocumentRetrievalTrace
    diagnostics: DocumentRAGDiagnostics = Field(default_factory=DocumentRAGDiagnostics)

class InformationRequirement(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    topic: Literal[
        "Return Eligibility",
        "Packaging Requirements",
        "Refund Processing",
        "Non-returnable Products",
        "Delivery Time",
        "Shipping Charges",
        "Order Tracking",
        "Other"
    ]

    search_query: str = Field(min_length=1, max_length=1000)


class QueryDecompositionResult(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    # HyDE is deliberately forced-only until evaluated.
    strategy: Literal["direct", "decomposition", "multi_query"] = "direct"

    requirements: list[InformationRequirement] = Field(
        min_length=1,
        max_length=5
    )


class MultiQueryResult(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    queries: list[Annotated[str, Field(min_length=1, max_length=1000)]] = Field(
        min_length=1, max_length=2
    )


class HypotheticalDocumentResult(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    hypothetical_document: str = Field(min_length=1, max_length=1200)


class AgentToolTrace(BaseModel):
    name: str
    arguments: dict | None = None
    result: dict


class AgentResponse(BaseModel):
    answer: str
    iterations: int
    tool_calls: list[AgentToolTrace] = Field(default_factory=list)
    outcome: Literal["answered", "iteration_limit", "tool_limit", "invalid_citation", "awaiting_approval"]
    approval: dict | None = None
