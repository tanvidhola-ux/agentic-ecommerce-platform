"""Multi-attribute constraints run in SQL before ranking and pagination."""
import json
from unittest.mock import AsyncMock, Mock

import pytest
import pytest_asyncio
from sqlalchemy import event, select
from sqlalchemy.dialects import postgresql

from app.ai.agent.tools.catalog import search_products
from tests.test_agent import catalog_tool
from app.ai.schemas import ProductSearchRequest
from app.ai.rag.product import ProductRAGService
from app.ai.ranking import reranker
from app.ai.llm.prompts import PRODUCT_SEARCH_RULES
from app.ai.agent.prompts import SYSTEM_PROMPT
from pydantic import ValidationError
from app.catalog.filters import attribute_matches
from app.catalog.models import Product
from app.catalog.repository import SQLAlchemyCatalogRepository
from app.catalog.schemas import CategoryCreate, ProductCreate
from app.catalog.service import CatalogService
from app.core.config import settings


@pytest_asyncio.fixture
async def shirts(db_session):
    catalog = CatalogService(SQLAlchemyCatalogRepository(db_session))
    category = await catalog.create_category(CategoryCreate(name="Clothing", slug="clothing"))
    products = {}
    for slug, attrs, price, stock in [
        ("medium-pink", {"Size": "M", "Color": "Pink", "Pieces": 50}, 600, 2),
        ("medium-pink-expensive", {"size": "m", "color": "PINK"}, 950, 3),
        ("large-pink", {"Size": "L", "Color": "Pink"}, 400, 2),
        ("medium-navy", {"Size": "M", "Color": "Navy"}, 300, 2),
        ("pink-missing-size", {"Color": "Pink"}, 200, 2),
        ("no-attributes", None, 100, 2),
        ("null-size", {"Size": None, "Color": "Pink"}, 150, 2),
        ("array-size", {"Size": ["M"], "Color": "Pink"}, 180, 2),
    ]:
        products[slug] = await catalog.create_product(ProductCreate(
            name=f"T-shirt {slug}", slug=slug, category_id=category.id,
            brand="Example", price=price, stock=stock, attributes=attrs,
        ))
    return catalog, products


@pytest.mark.asyncio
async def test_sql_matches_all_attributes_before_pagination(shirts, db_session):
    catalog, _ = shirts
    statements = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    engine = db_session.bind.sync_engine
    event.listen(engine, "before_cursor_execute", capture)
    try:
        rows = await catalog.list_products(
            attributes={"size": "M", "COLOR": "pink"},
            sort="price_asc", page=2, limit=1,
        )
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    assert [p.slug for p in rows] == ["medium-pink-expensive"]
    assert len(statements) == 1
    assert statements[0].upper().count("EXISTS") == 2
    assert "LIMIT" in statements[0].upper() and "OFFSET" in statements[0].upper()

    constrained = await catalog.list_products(
        attributes={"Size": "M", "Color": "Pink"}, max_price=800, limit=None,
    )
    assert [p.slug for p in constrained] == ["medium-pink"]


@pytest.mark.asyncio
async def test_numeric_scalar_and_missing_attributes(shirts):
    catalog, _ = shirts
    assert [p.slug for p in await catalog.list_products(
        attributes={"Pieces": "50"}, limit=None
    )] == ["medium-pink"]
    assert await catalog.list_products(attributes={"Color": "Purple"}, limit=None) == []
    assert await catalog.list_products(attributes={"Size": "null"}, limit=None) == []
    assert await catalog.list_products(attributes={"Size": '["M"]'}, limit=None) == []
    assert await catalog.list_products(attributes={"Color": "Pink' OR 1=1 --"}, limit=None) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["products", "semantic-search", "hybrid-search", "reranked-search"])
async def test_catalog_endpoints_share_filter(shirts, client, monkeypatch, path):
    model = Mock()
    model.predict.side_effect = lambda pairs, **kwargs: [1.0] * len(pairs)
    monkeypatch.setattr(reranker, "get_reranker_model", lambda: model)
    response = await client.get(f"/api/v1/catalog/{path}", params={
        "q": "T-shirt", "attributes": json.dumps({"Size": "M", "Color": "Pink"}),
        "max_price": 800,
    })
    assert response.status_code == 200, response.text
    assert [p["slug"] for p in response.json()] == ["medium-pink"]


@pytest.mark.asyncio
@pytest.mark.parametrize("attributes", ['not json', '[]', '{"Size":5}', '{"Size":""}'])
async def test_invalid_attribute_filter_returns_422(client, attributes):
    response = await client.get("/api/v1/catalog/hybrid-search", params={
        "q": "shirt", "attributes": attributes,
    })
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_agent_tool_uses_attributes(shirts):
    catalog, products = shirts
    result = await catalog_tool(catalog, "search_products", {
        "query": "T-shirt", "attributes": {"Size": "M", "Color": "Pink"}, "max_price": 800,
    })
    assert result["ok"] is True
    assert [p["id"] for p in result["data"]["products"]] == [products["medium-pink"].id]


@pytest.mark.asyncio
async def test_product_rag_attributes(shirts, monkeypatch):
    catalog, products = shirts
    monkeypatch.setattr(settings, "PRODUCT_RAG_USE_RERANKER", False)
    llm = AsyncMock()
    llm.chat.side_effect = [
        json.dumps({"query": "T-shirt", "max_price": 800,
                    "attributes": {"Size": "M", "Color": "Pink"}}),
        "One matching T-shirt.",
    ]
    response = await ProductRAGService(catalog, llm=llm).chat("Medium pink shirt under 800")
    assert [p.id for p in response.products] == [products["medium-pink"].id]


def test_postgresql_predicate_compiles_with_bound_parameters():
    query = select(Product).where(attribute_matches("postgresql", "Color", "Pink"))
    compiled = query.compile(dialect=postgresql.dialect())
    assert "json_each_text" in str(compiled)
    assert "EXISTS" in str(compiled)
    assert "pink" in compiled.params.values()
    assert "pink" not in str(compiled)


@pytest.mark.asyncio
@pytest.mark.parametrize("use_reranker", [False, True])
async def test_agent_and_rag_share_schema_filters_and_retriever(shirts, monkeypatch, use_reranker):
    catalog, products = shirts
    monkeypatch.setattr(settings, "PRODUCT_RAG_USE_RERANKER", use_reranker)
    model = Mock()
    model.predict.side_effect = lambda pairs, **kwargs: [1.0] * len(pairs)
    monkeypatch.setattr(reranker, "get_reranker_model", lambda: model)
    arguments = {
        "query": "T-shirt", "category_slug": "clothing", "brand": "Example",
        "min_price": 500, "max_price": 800, "attributes": {"Size": "M", "Color": "Pink"},
        "in_stock_only": True, "limit": 1,
    }
    llm = AsyncMock()
    llm.chat.side_effect = [json.dumps(arguments), "One matching T-shirt."]
    response = await ProductRAGService(catalog, llm=llm).chat("Find a matching shirt")
    tool = search_products
    assert issubclass(tool.args_schema, ProductSearchRequest)
    from langchain_core.utils.function_calling import convert_to_openai_tool
    # LangChain normalizes JSON Schema (e.g. strips titles) for tool calling.
    # Both still originate from the same Pydantic class.
    raw_schema = llm.chat.await_args_list[0].kwargs["schema"]
    assert raw_schema == ProductSearchRequest.model_json_schema()
    expected = convert_to_openai_tool(ProductSearchRequest)["function"]["parameters"]
    actual = convert_to_openai_tool(tool)["function"]["parameters"]
    assert actual["properties"] == expected["properties"]
    assert actual["required"] == expected["required"]
    # LangChain's tool schema may omit additionalProperties; strict Pydantic
    # validation still forbids extra arguments in the middleware.
    assert PRODUCT_SEARCH_RULES in llm.chat.await_args_list[0].args[0][0]["content"]
    assert PRODUCT_SEARCH_RULES in SYSTEM_PROMPT
    result = await catalog_tool(catalog, "search_products", arguments)
    assert result["ok"] is True
    assert [p.id for p in response.products] == [products["medium-pink"].id]
    assert result["data"]["products"] == json.loads(llm.chat.await_args_list[1].args[0][1]["content"])["products"]
    assert response.search_parameters.query == "T-shirt"
    assert response.search_parameters.model_dump(by_alias=True)["q"] == "T-shirt"
    assert llm.chat.await_count == 2
    assert model.predict.call_count == (2 if use_reranker else 0)


@pytest.mark.asyncio
async def test_agent_search_without_price_is_valid(shirts, monkeypatch):
    catalog, products = shirts
    monkeypatch.setattr(settings, "PRODUCT_RAG_USE_RERANKER", False)
    result = await catalog_tool(catalog, "search_products", {
        "query": "T-shirt", "attributes": {"Size": "M", "Color": "Pink"},
    })
    assert result["ok"] is True
    assert {p["id"] for p in result["data"]["products"]} == {
        products["medium-pink"].id, products["medium-pink-expensive"].id,
    }


@pytest.mark.parametrize("invalid", [
    {"limit": 51}, {"limit": 0}, {"max_price": "800"}, {"max_price": -1},
    {"min_price": 900, "max_price": 800}, {"min_score": 0.5},
])
def test_model_search_constraints(invalid):
    with pytest.raises(ValidationError):
        ProductSearchRequest(query="T-shirt", **invalid)


def test_one_schema_supports_all_result_limits():
    request = ProductSearchRequest(query="T-shirt")
    assert request.max_price is None
    assert request.limit == 5
    assert ProductSearchRequest.model_json_schema()["required"] == ["query"]
    for result_limit in (1, 5, 10, 20, 50):
        assert ProductSearchRequest(query="T-shirt", limit=result_limit).limit == result_limit
    candidate_request = request.model_copy(update={"limit": 20})
    assert type(candidate_request) is ProductSearchRequest
    assert candidate_request.limit == 20
    assert request.limit == 5


@pytest.mark.asyncio
@pytest.mark.parametrize("use_reranker", [False, True])
async def test_agent_and_rag_can_request_ten_products(db_session, monkeypatch, use_reranker):
    catalog = CatalogService(SQLAlchemyCatalogRepository(db_session))
    category = await catalog.create_category(CategoryCreate(name="Clothing", slug="clothing"))
    for i in range(12):
        await catalog.create_product(ProductCreate(
            name=f"T-shirt {i}", slug=f"shirt-{i}", category_id=category.id,
            brand="Example", price=100 + i, stock=5,
        ))
    monkeypatch.setattr(settings, "PRODUCT_RAG_USE_RERANKER", use_reranker)
    model = Mock()
    model.predict.side_effect = lambda pairs, **kwargs: list(range(len(pairs)))
    monkeypatch.setattr(reranker, "get_reranker_model", lambda: model)
    arguments = {"query": "T-shirt", "limit": 10}
    llm = AsyncMock()
    llm.chat.side_effect = [json.dumps(arguments), "Here are ten shirts."]
    response = await ProductRAGService(catalog, llm=llm).chat("Show ten shirts")
    result = await catalog_tool(catalog, "search_products", arguments)
    assert result["ok"] is True
    assert len(response.products) == len(result["data"]["products"]) == 10
    assert response.search_parameters.limit == 10
    assert llm.chat.await_count == 2
    if use_reranker:
        assert model.predict.call_count == 2
        assert all(len(call.args[0]) == 12 for call in model.predict.call_args_list)
    else:
        model.predict.assert_not_called()
