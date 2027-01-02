"""Tests use an in-memory SQL/vector store and simulate model responses."""
import json
from unittest.mock import AsyncMock

import httpx
import pytest
from pydantic import ValidationError
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.utils.function_calling import convert_to_openai_tool

from app.ai.agent import service as agent_module
from app.ai.agent.service import AgentService
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.outputs import ChatResult, ChatGeneration
from langchain.tools import tool
from app.ai.agent.context import AgentContext
from app.ai.agent.graph import build_agent_graph
from app.ai.agent.tools.catalog import StockArguments, search_products, get_product_stock
from app.ai.schemas import ProductSearchRequest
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


def mock_tools():
    handler = AsyncMock(return_value={"product_id": 5, "stock": 8})

    @tool(args_schema=StockArguments)
    async def get_product_stock(product_id: int):
        """Check stock."""
        return await handler(product_id=product_id)

    return [get_product_stock], handler


class FakeLLM:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.requests = []

    async def invoke(self, messages, *, tools=None, schema=None):
        recorded = []
        for msg in messages:
            if isinstance(msg, AIMessage):
                raw = {"role": "assistant", "content": msg.content}
                if msg.tool_calls:
                    raw["tool_calls"] = [{"id": c["id"], "function": {
                        "index": 0, "name": c["name"], "arguments": c["args"],
                    }} for c in msg.tool_calls]
            elif isinstance(msg, ToolMessage):
                raw = {"role": "tool", "tool_name": msg.name, "tool_call_id": msg.tool_call_id,
                       "content": msg.content}
            else:
                raw = {"role": "system" if msg.type == "system" else "user", "content": msg.content}
            recorded.append(raw)
        self.requests.append((recorded, [convert_to_openai_tool(t) for t in (tools or [])]))
        response = next(self.responses)
        return AIMessage(content=response["content"], tool_calls=[
            {"id": c["id"], "name": c["function"]["name"],
             "args": c["function"]["arguments"]} for c in response.get("tool_calls", [])
        ])


class FakeChatModel(BaseChatModel):
    delegate: object = None

    @property
    def _llm_type(self):
        return "scripted-test-model"

    def bind_tools(self, tools, **kwargs):
        return self.bind(tools=tools, **kwargs)

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        raise NotImplementedError

    async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):
        fake = self.delegate if self.delegate is not None else agent_module.OllamaClient()
        message = await fake.invoke(messages, tools=kwargs.get("tools"))
        return ChatResult(generations=[ChatGeneration(message=message)])


def make_agent(tools, llm, context=None, store=None, **limits):
    context = context or AgentContext(**limits)
    graph = build_agent_graph(store=store, model=FakeChatModel(delegate=llm), tools=tools)
    return AgentService(context, graph=graph)


async def run_tool(tools, name, args, context=None, store=None):
    llm = FakeLLM([assistant(call(name, args)), assistant(content="Done")])
    response = await make_agent(tools, llm, context, store).chat("Test tool")
    return response.tool_calls[0].result


async def catalog_tool(catalog, name, args):
    return await run_tool([search_products, get_product_stock], name, args, AgentContext(catalog=catalog))


def test_native_schema_hides_runtime():
    schema = convert_to_openai_tool(get_product_stock)["function"]
    assert schema["name"] == "get_product_stock"
    assert schema["parameters"]["required"] == ["product_id"]
    assert schema["parameters"]["properties"]["product_id"]["type"] == "integer"
    assert "runtime" not in schema["parameters"]["properties"]


@pytest.mark.asyncio
@pytest.mark.parametrize("arguments", [{}, {"product_id": "5"}, {"product_id": True},
                                     {"product_id": -1}, {"product_id": 5, "user_id": 20}])
async def test_invalid_arguments_never_execute(arguments):
    tools, handler = mock_tools()
    result = await run_tool(tools, "get_product_stock", arguments)
    assert result["ok"] is False
    assert result["error"] == "invalid_arguments"
    assert result["details"]
    assert all("input" not in detail and "url" not in detail for detail in result["details"])
    handler.assert_not_called()


@pytest.mark.asyncio
async def test_unknown_tool_never_executes():
    tools, handler = mock_tools()
    assert await run_tool(tools, "delete_product", {"product_id": 5}) == {
        "ok": False, "error": "unknown_tool"
    }
    handler.assert_not_called()


@pytest.mark.asyncio
async def test_greeting_stops_without_tool_calls():
    tools, handler = mock_tools()
    llm = FakeLLM([assistant(content="Hello!")])
    response = await make_agent(tools, llm).chat("Hello")
    assert response.answer == "Hello!"
    assert response.iterations == 1
    assert response.tool_calls == []
    handler.assert_not_called()


@pytest.mark.asyncio
async def test_tool_cycle_preserves_native_message_and_result():
    tools, handler = mock_tools()
    original = assistant(call())
    llm = FakeLLM([original, assistant(content="Eight in stock.")])
    response = await make_agent(tools, llm).chat("Stock of product 5?")
    assert response.iterations == 2
    assert response.outcome == "answered"
    handler.assert_awaited_once_with(product_id=5)
    messages, tools = llm.requests[1]
    assert messages[2]["tool_calls"][0]["function"] == original["tool_calls"][0]["function"]
    assert messages[3]["tool_call_id"] == messages[2]["tool_calls"][0]["id"]
    assert messages[3]["role"] == "tool"
    assert messages[3]["tool_name"] == "get_product_stock"
    assert json.loads(messages[3]["content"])["data"]["stock"] == 8
    assert tools[0]["function"]["name"] == "get_product_stock"


@pytest.mark.asyncio
async def test_multiple_tool_calls_and_iteration_limit():
    tools, handler = mock_tools()
    llm = FakeLLM([assistant(call(), call(args={"product_id": 6})), assistant(call())])
    result = await make_agent(tools, llm, max_iterations=2).chat("Check stock")
    assert result.outcome == "iteration_limit"
    assert result.iterations == 2
    assert handler.await_count == 2
    assert [m["role"] for m in llm.requests[1][0]] == ["system", "user", "assistant", "tool", "tool"]


@pytest.mark.asyncio
async def test_tool_budget():
    tools, handler = mock_tools()
    llm = FakeLLM([assistant(call(), call())])
    result = await make_agent(tools, llm, max_tool_calls=1).chat("Check stock")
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
    stock = await catalog_tool(catalog, "get_product_stock", {"product_id": product.id})
    assert stock["data"]["stock"] == 8
    assert stock["data"]["in_stock"] is True
    missing = await catalog_tool(catalog, "get_product_stock", {"product_id": 999999})
    assert missing == {"ok": False, "error": "not_found"}

    search = await catalog_tool(catalog, "search_products", {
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
    llm.invoke.side_effect = httpx.ReadTimeout("offline")
    monkeypatch.setattr(agent_module, "OllamaClient", lambda: llm)
    response = await user_client.post("/api/v1/ai/agent", json={"message": "Hello"})
    assert response.status_code == 503
    assert response.json()["detail"] == "Agent service unavailable."


@pytest.mark.asyncio
async def test_ollama_adapter_retains_chat_contract(monkeypatch):
    client = OllamaClient("test")
    model = AsyncMock()
    model.ainvoke.return_value = AIMessage(content="RAG reply")
    monkeypatch.setattr(client, "_model", lambda schema=None: model)
    assert await client.chat([{"role": "user", "content": "Question"}], schema={"type": "object"}) == "RAG reply"
    assert model.ainvoke.await_args.args[0][0].type == "human"


def test_search_invalid_price_range():
    with pytest.raises(ValidationError):
        ProductSearchRequest(query="laptop", min_price=100, max_price=50)


@pytest.mark.asyncio
async def test_real_langchain_ollama_wire_protocol(monkeypatch):
    """Run the actual ChatOllama adapter, using a local mock HTTP transport."""
    from langchain_ollama import ChatOllama
    from langchain_core.messages import HumanMessage, ToolMessage

    requests = []
    def handler(request):
        body = json.loads(request.content)
        requests.append(body)
        if len(requests) == 1:
            message = {"role": "assistant", "content": "",
                       "tool_calls": [{"function": {"name": "get_product_stock", "arguments": {"product_id": 5}}}]}
        else:
            message = {"role": "assistant", "content": "Eight units."}
        return httpx.Response(200, json={"model": "test", "message": message, "done": True})

    client = OllamaClient("test")
    monkeypatch.setattr(client, "_model", lambda schema=None: ChatOllama(
        model="test", base_url="http://ollama.test", format=schema,
        client_kwargs={"transport": httpx.MockTransport(handler), "trust_env": False},
    ))
    tools, _ = mock_tools()
    message = await client.invoke([HumanMessage(content="Stock?")], tools=tools)
    assert message.tool_calls[0]["args"] == {"product_id": 5}
    reply = await client.invoke([
        HumanMessage(content="Stock?"), message,
        ToolMessage(content="8", tool_call_id=message.tool_calls[0]["id"], name="get_product_stock"),
    ], tools=tools)
    assert reply.content == "Eight units."
    assert requests[0]["tools"][0]["function"]["name"] == "get_product_stock"
    assert requests[1]["messages"][-1]["role"] == "tool"


@pytest.mark.asyncio
async def test_native_agent_chatollama_wire_protocol():
    from langchain_ollama import ChatOllama

    requests = []
    def handler(request):
        body = json.loads(request.content)
        requests.append(body)
        message = ({"role": "assistant", "content": "",
                    "tool_calls": [{"function": {"name": "get_product_stock", "arguments": {"product_id": 5}}}]}
                   if len(requests) == 1 else {"role": "assistant", "content": "Eight units."})
        return httpx.Response(200, json={"model": "test", "message": message, "done": True})

    model = ChatOllama(model="test", base_url="http://ollama.test",
                       client_kwargs={"transport": httpx.MockTransport(handler), "trust_env": False})
    tools, stock = mock_tools()
    graph = build_agent_graph(model=model, tools=tools)
    response = await AgentService(AgentContext(), graph=graph).chat("Stock?")
    assert response.answer == "Eight units."
    stock.assert_awaited_once_with(product_id=5)
    assert len(requests) == 2
    assert requests[0]["tools"][0]["function"]["name"] == "get_product_stock"
    assert requests[1]["messages"][-1]["role"] == "tool"
