"""Actual LangGraph interrupts and backend services; scripted model only."""
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.ai.agent import service as agent_module
from app.ai.agent.graph import build_agent_graph
from app.ai.router import get_agent_graph
from app.auth.entities import UserEntity
from app.core.dependencies import get_current_user
from app.main import app
from app.orders.models import Order
from tests.test_agent import FakeLLM, assistant, call, seed_catalog
from tests.test_catalog_cart import _seed_checkout_cart, _seed_cancellable_order

BASE = "/api/v1/ai"


async def propose(client, monkeypatch, name, args, question="Please do the action"):
    model = FakeLLM([assistant(call(name, args)), assistant(content="Done.")])
    monkeypatch.setattr(agent_module, "OllamaClient", lambda: model)
    result = await client.post(f"{BASE}/agent", json={"message": question})
    assert result.status_code == 200, result.text
    data = result.json()
    assert data["outcome"] == "awaiting_approval", data
    assert data["approval"]["tool"] == name
    return data


async def decide(client, data, approve=True):
    return await client.post(f"{BASE}/conversations/{data['conversation_id']}/approval",
                             json={"approval_id": data["approval"]["approval_id"], "approve": approve})


@pytest.mark.asyncio
async def test_add_requires_approval_and_cannot_replay(user_client, db_session, monkeypatch):
    _, product = await seed_catalog(db_session)
    data = await propose(user_client, monkeypatch, "add_to_cart", {"product_id": product.id, "quantity": 2})
    assert (await user_client.get("/api/v1/orders/cart")).json()["items"] == []
    # Writing the word yes to the chat endpoint is not approval.
    assert (await user_client.post(f"{BASE}/agent", json={
        "conversation_id": data["conversation_id"], "message": "yes"})).status_code == 409
    result = await decide(user_client, data)
    assert result.status_code == 200, result.text
    assert result.json()["tool_calls"][-1]["result"]["ok"]
    assert (await user_client.get("/api/v1/orders/cart")).json()["items"][0]["quantity"] == 2
    assert (await decide(user_client, data)).status_code == 404
    assert (await user_client.get("/api/v1/orders/cart")).json()["items"][0]["quantity"] == 2
    cid = data["conversation_id"]
    history = (await user_client.get(f"{BASE}/conversations/{cid}/messages")).json()
    assert [m["content"] for m in history] == ["Please do the action", result.json()["answer"]]
    llm = FakeLLM([assistant(content="Next answer")])
    monkeypatch.setattr(agent_module, "OllamaClient", lambda: llm)
    followup = await user_client.post(f"{BASE}/agent", json={"conversation_id": cid, "message": "What did you do?"})
    assert followup.status_code == 200, followup.text
    assert [m["role"] for m in llm.requests[0][0]] == ["system", "user", "assistant", "user"]


@pytest.mark.asyncio
async def test_rejection_and_cross_user_access(user_client, db_session, monkeypatch):
    _, product = await seed_catalog(db_session)
    data = await propose(user_client, monkeypatch, "add_to_cart", {"product_id": product.id})
    own_user = app.dependency_overrides[get_current_user]
    async def other():
        return UserEntity(id=2, email="other@test.com", hashed_password="")
    app.dependency_overrides[get_current_user] = other
    assert (await decide(user_client, data)).status_code == 404
    app.dependency_overrides[get_current_user] = own_user
    bad = dict(data)
    bad["approval"] = {**data["approval"], "approval_id": str(uuid4())}
    assert (await decide(user_client, bad)).status_code == 404
    result = await decide(user_client, data, False)
    assert result.status_code == 200, result.text
    assert "rejected" in result.json()["answer"].lower()
    assert (await user_client.get("/api/v1/orders/cart")).json()["items"] == []


@pytest.mark.asyncio
async def test_checkout_preview_then_order(user_client, db_session, monkeypatch):
    address, product = await _seed_checkout_cart(db_session)
    data = await propose(user_client, monkeypatch, "place_order", {"address_id": address})
    assert data["approval"]["preview"]["final_total"] == "20.00"
    assert (await db_session.scalars(select(Order))).all() == []
    result = await decide(user_client, data)
    assert result.status_code == 200, result.text
    assert result.json()["tool_calls"][-1]["result"]["ok"], result.text
    assert len((await db_session.scalars(select(Order))).all()) == 1
    assert (await decide(user_client, data)).status_code == 404


@pytest.mark.asyncio
async def test_checkout_changed_cart_aborts(user_client, db_session, monkeypatch):
    address, product = await _seed_checkout_cart(db_session)
    data = await propose(user_client, monkeypatch, "place_order", {"address_id": address})
    response = await user_client.post("/api/v1/orders/cart/items", json={"product_id": product, "quantity": 1})
    assert response.status_code == 200
    result = await decide(user_client, data)
    assert result.status_code == 200, result.text
    assert result.json()["tool_calls"][-1]["result"]["error"] == "preview_changed"
    assert (await db_session.scalars(select(Order))).all() == []


@pytest.mark.asyncio
async def test_cancel_requires_approval(user_client, db_session, monkeypatch):
    await _seed_cancellable_order(db_session)
    data = await propose(user_client, monkeypatch, "cancel_order", {"order_tracking_id": "ORD-CANCEL-001"})
    before = (await user_client.get("/api/v1/orders/history/ORD-CANCEL-001")).json()
    assert before["order_status"] == "Processing"
    result = await decide(user_client, data)
    assert result.status_code == 200, result.text
    assert result.json()["tool_calls"][-1]["result"]["ok"], result.text
    after = (await user_client.get("/api/v1/orders/history/ORD-CANCEL-001")).json()
    assert after["order_status"].lower() == "cancelled"


@pytest.mark.asyncio
async def test_sqlite_checkpoint_survives_reopening(user_client, db_session, monkeypatch, tmp_path):
    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
    _, product = await seed_catalog(db_session)
    path = str(tmp_path / "checkpoints.sqlite")
    async with AsyncSqliteSaver.from_conn_string(path) as saver:
        graph = build_agent_graph(saver)
        app.dependency_overrides[get_agent_graph] = lambda: graph
        data = await propose(user_client, monkeypatch, "add_to_cart", {"product_id": product.id})
    # New compiled graph and saver, same database file; continue the native loop on resume.
    async with AsyncSqliteSaver.from_conn_string(path) as saver:
        graph = build_agent_graph(saver)
        app.dependency_overrides[get_agent_graph] = lambda: graph
        result = await decide(user_client, data)
        assert result.status_code == 200, result.text
        assert result.json()["tool_calls"][-1]["result"]["ok"]


@pytest.mark.asyncio
async def test_read_and_remove_cart_item(user_client, db_session, monkeypatch):
    address, product = await _seed_checkout_cart(db_session)
    cart = (await user_client.get("/api/v1/orders/cart")).json()
    item_id = cart["items"][0]["id"]
    data = await propose(user_client, monkeypatch, "remove_from_cart", {"item_id": item_id})
    snapshot = await user_client.get(f"{BASE}/conversations/{data['conversation_id']}/approval")
    assert snapshot.json()["approval"]["approval_id"] == data["approval"]["approval_id"]
    wrong = await user_client.post(f"{BASE}/conversations/{data['conversation_id']}/approval",
                                   json={"approval_id": data["approval"]["approval_id"], "approve": "true"})
    assert wrong.status_code == 422
    assert (await user_client.get("/api/v1/orders/cart")).json()["items"]
    assert (await decide(user_client, data)).json()["tool_calls"][-1]["result"]["ok"]
    assert (await user_client.get("/api/v1/orders/cart")).json()["items"] == []


@pytest.mark.asyncio
async def test_mixed_write_batch_does_not_execute_any_tools(user_client, db_session, monkeypatch):
    _, product = await seed_catalog(db_session)
    llm = FakeLLM([
        assistant(call("add_to_cart", {"product_id": product.id}), call("view_cart", {})),
        assistant(content="Please confirm one action at a time."),
    ])
    monkeypatch.setattr(agent_module, "OllamaClient", lambda: llm)
    result = await user_client.post(f"{BASE}/agent", json={"message": "Add and show cart"})
    assert result.status_code == 200, result.text
    assert all(t["result"]["error"] == "request_action_alone" for t in result.json()["tool_calls"])
    assert (await user_client.get("/api/v1/orders/cart")).json()["items"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("approve_checkout", [True, False])
async def test_native_agent_continues_from_search_to_cart_to_checkout(
    user_client, db_session, monkeypatch, approve_checkout,
):
    from app.ai.memory.models import Conversation
    address, _ = await _seed_checkout_cart(db_session)
    # Start with an empty cart and index the real HP laptop through the catalog.
    item = (await user_client.get("/api/v1/orders/cart")).json()["items"][0]
    assert (await user_client.delete(f"/api/v1/orders/cart/items/{item['id']}")).status_code in (200, 204)
    _, product = await seed_catalog(db_session)
    model = FakeLLM([
        assistant(call("search_products", {"query": "laptop for ML", "brand": "HP", "max_price": 80000})),
        assistant(call("add_to_cart", {"product_id": product.id, "quantity": 1})),
        assistant(call("place_order", {"address_id": address})),
        assistant(content="Your purchase is complete."),
    ])
    monkeypatch.setattr(agent_module, "OllamaClient", lambda: model)
    start = await user_client.post(f"{BASE}/agent", json={
        "message": f"Find HP laptop for ML under 80000, add it and place order with address {address}",
    })
    assert start.status_code == 200, start.text
    first = start.json()
    cid = first["conversation_id"]
    assert first["approval"]["tool"] == "add_to_cart"
    assert [t["name"] for t in first["tool_calls"]] == ["search_products"]
    assert (await user_client.get("/api/v1/orders/cart")).json()["items"] == []
    second = await decide(user_client, first)
    assert second.status_code == 200, second.text
    checkout = second.json()
    assert checkout["outcome"] == "awaiting_approval"
    assert checkout["conversation_id"] == cid
    assert checkout["approval"]["tool"] == "place_order"
    assert checkout["approval"]["approval_id"] != first["approval"]["approval_id"]
    assert [t["name"] for t in checkout["tool_calls"]] == ["search_products", "add_to_cart"]
    assert (await db_session.scalars(select(Order))).all() == []
    assert (await db_session.get(Conversation, cid, populate_existing=True)).turn_count == 0
    assert (await decide(user_client, first)).status_code == 404
    final = await decide(user_client, checkout, approve_checkout)
    assert final.status_code == 200, final.text
    assert final.json()["outcome"] == "answered"
    assert (await db_session.get(Conversation, cid, populate_existing=True)).turn_count == 1
    assert len((await user_client.get(f"{BASE}/conversations/{cid}/messages")).json()) == 2
    assert (await decide(user_client, checkout)).status_code == 404
    orders = (await db_session.scalars(select(Order))).all()
    assert len(orders) == int(approve_checkout)
    if approve_checkout:
        assert final.json()["tool_calls"][-1]["result"]["ok"]
        assert "placed" in final.json()["answer"]
    else:
        assert final.json()["tool_calls"][-1]["result"]["error"] == "customer_rejected"
        assert "Item added to your cart." in final.json()["answer"]
        assert (await user_client.get("/api/v1/orders/cart")).json()["items"][0]["product_id"] == product.id


@pytest.mark.asyncio
async def test_after_approved_add_agent_can_ask_for_missing_address(user_client, db_session, monkeypatch):
    _, product = await seed_catalog(db_session)
    model = FakeLLM([
        assistant(call("add_to_cart", {"product_id": product.id})),
        assistant(content="Which shipping address ID should I use?"),
    ])
    monkeypatch.setattr(agent_module, "OllamaClient", lambda: model)
    first = (await user_client.post(f"{BASE}/agent", json={"message": "Add this and order it"})).json()
    final = await decide(user_client, first)
    assert final.status_code == 200, final.text
    assert "Which shipping address ID" in final.json()["answer"]
    assert "Item added to your cart." in final.json()["answer"]
