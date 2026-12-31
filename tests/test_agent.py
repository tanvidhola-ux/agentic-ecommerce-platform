"""Tests use an in-memory SQL/vector store and simulate model responses."""
import copy
import json
from unittest.mock import AsyncMock

import httpx
import pytest
from pydantic import ValidationError

from app.ai.agent import service as agent_module
from app.ai.agent.service import AgentService
from app.ai.agent.tools.base import Tool
from app.ai.agent.tools.catalog import StockArguments, build_catalog_registry
from app.ai.schemas import ProductSearchRequest
from app.ai.agent.tools.executor import ToolExecutor
from app.ai.agent.tools.registry import ToolRegistry
from app.ai.llm.client import OllamaClient
from app.catalog.repository import SQLAlchemyCatalogRepository
from app.catalog.service import CatalogService
from app.catalog.schemas import CategoryCreate, ProductCreate


def call(name="get_product_stock", args=None):
    return {"id": "call_example", "function": {
        "index": 0, "name": name, "arguments": args if args is not None else {"product_id": 5},
    }}


def assistant(*calls, content=""):
    message = {"role": "assistant", "content": content}
    if calls:
        message["tool_calls"] = list(calls)
    return message


def mock_registry():
    registry = ToolRegistry()
    handler = AsyncMock(return_value={"product_id": 5, "stock": 8})
    registry.register(Tool("get_product_stock", "Check stock", StockArguments, handler))
    return registry, handler


class FakeLLM:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.requests = []

    async def chat_with_tools(self, messages, tools):
        self.requests.append(copy.deepcopy((messages, tools)))
        return next(self.responses)


def test_registry_schema_and_duplicate():
    registry, handler = mock_registry()
    schema = registry.schemas()[0]["function"]
    assert schema["name"] == "get_product_stock"
    assert schema["parameters"]["required"] == ["product_id"]
    assert schema["parameters"]["properties"]["product_id"]["type"] == "integer"
    assert registry.get("get_product_stock").handler is handler
    assert registry.get("not_registered") is None
    with pytest.raises(ValueError):
        registry.register(registry.get("get_product_stock"))


@pytest.mark.asyncio
@pytest.mark.parametrize("arguments", [{}, {"product_id": "5"}, {"product_id": True},
                                     {"product_id": -1}, {"product_id": 5, "user_id": 20}, None])
async def test_invalid_arguments_never_execute(arguments):
    registry, handler = mock_registry()
    result = await ToolExecutor(registry).execute("get_product_stock", arguments)
    assert result["ok"] is False
    assert result["error"] == "invalid_arguments"
    assert result["details"]
    assert all("input" not in detail and "url" not in detail for detail in result["details"])
    handler.assert_not_called()


@pytest.mark.asyncio
async def test_unknown_tool_never_executes():
    registry, handler = mock_registry()
    assert await ToolExecutor(registry).execute("delete_product", {"product_id": 5}) == {
        "ok": False, "error": "unknown_tool"
    }
    handler.assert_not_called()


@pytest.mark.asyncio
async def test_greeting_stops_without_tool_calls():
    registry, handler = mock_registry()
    llm = FakeLLM([assistant(content="Hello!")])
    response = await AgentService(registry, llm=llm).chat("Hello")
    assert response.answer == "Hello!"
    assert response.iterations == 1
    assert response.tool_calls == []
    handler.assert_not_called()


@pytest.mark.asyncio
async def test_tool_cycle_preserves_native_message_and_result():
    registry, handler = mock_registry()
    original = assistant(call())
    llm = FakeLLM([original, assistant(content="Eight in stock.")])
    response = await AgentService(registry, llm=llm).chat("Stock of product 5?")
    assert response.iterations == 2
    assert response.outcome == "answered"
    handler.assert_awaited_once_with(product_id=5)
    messages, tools = llm.requests[1]
    assert messages[2] == original
    assert messages[3]["role"] == "tool"
    assert messages[3]["tool_name"] == "get_product_stock"
    assert json.loads(messages[3]["content"])["data"]["stock"] == 8
    assert tools == registry.schemas()


@pytest.mark.asyncio
async def test_multiple_tool_calls_and_iteration_limit():
    registry, handler = mock_registry()
    llm = FakeLLM([assistant(call(), call(args={"product_id": 6})), assistant(call())])
    result = await AgentService(registry, llm=llm, max_iterations=2).chat("Check stock")
    assert result.outcome == "iteration_limit"
    assert result.iterations == 2
    assert handler.await_count == 2
    assert [m["role"] for m in llm.requests[1][0]] == ["system", "user", "assistant", "tool", "tool"]


@pytest.mark.asyncio
async def test_tool_budget():
    registry, handler = mock_registry()
    llm = FakeLLM([assistant(call(), call())])
    result = await AgentService(registry, llm=llm, max_tool_calls=1).chat("Check stock")
    assert result.outcome == "tool_limit"
    handler.assert_not_called()


async def seed_catalog(db_session):
    catalog = CatalogService(SQLAlchemyCatalogRepository(db_session))
    category = await catalog.create_category(CategoryCreate(name="Laptops", slug="laptops"))
    product = await catalog.create_product(ProductCreate(
        name="HP Laptop", slug="hp-laptop", brand="HP", price=74990,
        stock=8, category_id=category.id,
    ))
    await catalog.create_product(ProductCreate(
        name="HP Expensive Laptop", slug="expensive-hp", brand="HP",
        price=90000, stock=10, category_id=category.id,
    ))
    await catalog.create_product(ProductCreate(
        name="Dell Laptop", slug="dell-laptop", brand="Dell",
        price=52000, stock=12, category_id=category.id,
    ))
    return catalog, product


@pytest.mark.asyncio
async def test_real_catalog_tools(db_session):
    catalog, product = await seed_catalog(db_session)
    executor = ToolExecutor(build_catalog_registry(catalog))
    stock = await executor.execute("get_product_stock", {"product_id": product.id})
    assert stock["data"]["stock"] == 8
    assert stock["data"]["in_stock"] is True
    missing = await executor.execute("get_product_stock", {"product_id": 999999})
    assert missing == {"ok": False, "error": "not_found"}

    search = await executor.execute("search_products", {
        "query": "laptop", "brand": "HP", "max_price": 80000,
    })
    assert [p["id"] for p in search["data"]["products"]] == [product.id]


@pytest.mark.asyncio
async def test_agent_endpoint_sequential_search_then_stock(user_client, db_session, monkeypatch):
    _, product = await seed_catalog(db_session)
    llm = FakeLLM([
        assistant(call("search_products", {"query": "laptop", "brand": "HP", "max_price": 80000})),
        assistant(call(args={"product_id": product.id})),
        assistant(content="The HP laptop has 8 units available."),
    ])
    monkeypatch.setattr(agent_module, "OllamaClient", lambda: llm)
    response = await user_client.post("/api/v1/ai/agent", json={"message": "Find HP laptops below 80000 and check stock"})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["iterations"] == 3
    assert [t["name"] for t in data["tool_calls"]] == ["search_products", "get_product_stock"]
    assert data["tool_calls"][1]["result"]["data"]["product_id"] == product.id
    assert data["tool_calls"][1]["result"]["data"]["stock"] == 8


@pytest.mark.asyncio
async def test_agent_requires_authentication(client):
    response = await client.post("/api/v1/ai/agent", json={"message": "Hello"})
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_model_transport_error_returns_503(user_client, monkeypatch):
    llm = AsyncMock()
    llm.chat_with_tools.side_effect = httpx.ReadTimeout("offline")
    monkeypatch.setattr(agent_module, "OllamaClient", lambda: llm)
    response = await user_client.post("/api/v1/ai/agent", json={"message": "Hello"})
    assert response.status_code == 503
    assert response.json()["detail"] == "Agent service unavailable."


@pytest.mark.asyncio
async def test_ollama_adapter_retains_old_chat_contract(monkeypatch):
    client = OllamaClient("test")
    original = assistant(call())
    request = AsyncMock(side_effect=[assistant(content="RAG reply"), original])
    monkeypatch.setattr(client, "_request", request)
    assert await client.chat([], schema={"type": "object"}) == "RAG reply"
    assert await client.chat_with_tools([], [{"type": "function"}]) == original
    assert request.await_args_list[0].kwargs == {"schema": {"type": "object"}}
    assert request.await_args_list[1].kwargs == {"tools": [{"type": "function"}]}


def test_search_invalid_price_range():
    with pytest.raises(ValidationError):
        ProductSearchRequest(query="laptop", min_price=100, max_price=50)
