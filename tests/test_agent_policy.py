"""Policy integration tests, using the existing retrieval pipeline."""
from unittest.mock import AsyncMock

import pytest

from app.ai.agent import service as agent_module
from app.ai.agent.tools.executor import ToolExecutor
from app.ai.agent.tools.policies import PolicyTools, build_policy_tool
from app.ai.agent.tools.registry import ToolRegistry
from app.ai.indexing.knowledge_index import index_chunks
from app.ai.schemas import DocumentRetrievalTrace
from app.catalog.repository import SQLAlchemyCatalogRepository
from app.catalog.schemas import CategoryCreate, ProductCreate
from app.catalog.service import CatalogService
from app.core.config import settings
from tests.test_agent import FakeLLM, assistant, call


@pytest.fixture
def direct_policies(monkeypatch):
    monkeypatch.setattr(settings, "DOCUMENT_RAG_RETRIEVAL_MODE", "direct")
    monkeypatch.setattr(settings, "DOCUMENT_RAG_USE_RERANKER", False)


@pytest.mark.asyncio
async def test_policy_tool_reuses_real_index_without_generating_answer(direct_policies):
    index_chunks([{
        "chunk_id": "return_policy.md:1",
        "source": "return_policy.md",
        "section": "Return Eligibility",
        "text": "Electronics can be returned within 7 days of delivery.",
    }])
    llm = AsyncMock()
    registry = ToolRegistry()
    registry.register(build_policy_tool(llm))
    result = await ToolExecutor(registry).execute("search_policy", {"question": "Return period?"})
    assert result["ok"] is True
    assert result["data"] == {
        "retrieval_strategy": "direct",
        "sources": [{
            "citation_id": "return_policy.md:1",
            "source": "return_policy.md",
            "section": "Return Eligibility",
            "text": "Electronics can be returned within 7 days of delivery.",
        }],
    }
    llm.chat.assert_not_called()


@pytest.mark.asyncio
async def test_no_hypothetical_text_or_generated_answer_returned():
    trace = DocumentRetrievalTrace(
        strategy="hyde", search_queries=["Where is my parcel?", "Invented tracking web page"],
        reason="forced_hyde",
    )
    retrieval = AsyncMock()
    retrieval.retrieve.return_value = (trace, [{
        "chunk_id": "shipping_policy.md:3",
        "source": "shipping_policy.md", "section": "Order Tracking",
        "text": "Customers can track their orders through their order history.",
        "score": 0.7, "retrieval_query": "Invented tracking web page",
    }])
    tool = PolicyTools(AsyncMock(), retrieval=retrieval)
    result = await tool.search_policy("Where is my parcel?")
    assert "Invented tracking web page" not in str(result)
    assert result["sources"][0]["citation_id"] == "shipping_policy.md:3"


@pytest.mark.asyncio
async def test_empty_policy_sources_returned_without_guessing():
    retrieval = AsyncMock()
    retrieval.retrieve.return_value = (DocumentRetrievalTrace(
        strategy="direct", search_queries=["International shipping?"], reason="forced_direct",
    ), [])
    assert await PolicyTools(AsyncMock(), retrieval=retrieval).search_policy(
        "International shipping?"
    ) == {"retrieval_strategy": "direct", "sources": []}


@pytest.mark.asyncio
async def test_policy_schema_rejects_missing_question(direct_policies):
    registry = ToolRegistry()
    registry.register(build_policy_tool(AsyncMock()))
    result = await ToolExecutor(registry).execute("search_policy", {})
    assert result["ok"] is False
    assert result["error"] == "invalid_arguments"


@pytest.mark.asyncio
async def test_agent_combines_product_and_policy(user_client, db_session, monkeypatch, direct_policies):
    catalog = CatalogService(SQLAlchemyCatalogRepository(db_session))
    category = await catalog.create_category(CategoryCreate(name="Laptops", slug="laptops"))
    product = await catalog.create_product(ProductCreate(
        name="HP Laptop", slug="hp-laptop", category_id=category.id,
        brand="HP", price=74990, stock=8,
    ))
    index_chunks([{
        "chunk_id": "return_policy.md:1",
        "source": "return_policy.md", "section": "Return Eligibility",
        "text": "Electronics can be returned within 7 days of delivery.",
    }])
    llm = FakeLLM([
        assistant(call("search_products", {"query": "laptop", "brand": "HP", "max_price": 80000})),
        assistant(call("search_policy", {"question": "Can electronics be returned?"})),
        assistant(content="HP Laptop costs 74990. Electronics can be returned within 7 days [return_policy.md:1]."),
    ])
    monkeypatch.setattr(agent_module, "OllamaClient", lambda: llm)
    response = await user_client.post("/api/v1/ai/agent", json={
        "message": "Find an HP laptop under 80000 and tell me the return period."
    })
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["iterations"] == 3
    assert [t["name"] for t in data["tool_calls"]] == ["search_products", "search_policy"]
    assert data["tool_calls"][0]["result"]["data"]["products"][0]["id"] == product.id
    assert data["tool_calls"][1]["result"]["data"]["sources"][0]["citation_id"] == "return_policy.md:1"
    assert "[return_policy.md:1]" in data["answer"]
    schemas = llm.requests[0][1]
    assert {t["function"]["name"] for t in schemas} == {
        "search_products", "get_product_stock", "search_policy", "search_memory",
        "save_memory", "forget_memory",
    }
