"""Multi-attribute constraints run in SQL before ranking and pagination."""
import json
from unittest.mock import AsyncMock, Mock

import pytest
import pytest_asyncio
from sqlalchemy import event, select
from sqlalchemy.dialects import postgresql

from app.ai.agent.tools.catalog import build_catalog_registry
from app.ai.agent.tools.executor import ToolExecutor
from app.ai.rag.product import ProductRAGService
from app.ai.ranking import reranker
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
    result = await ToolExecutor(build_catalog_registry(catalog)).execute("search_products", {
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
        json.dumps({"q": "T-shirt", "max_price": 800,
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
