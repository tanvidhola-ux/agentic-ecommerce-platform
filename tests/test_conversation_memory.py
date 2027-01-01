"""Test short-term memory and ownership without a real Ollama model."""
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import func, select

from app.ai.agent import service as agent_module
from app.ai.memory.models import Conversation, ConversationMessage
from app.ai.memory.repository import ConversationRepository
from app.auth.entities import UserEntity
from app.core.config import settings
from app.core.dependencies import get_current_user
from app.main import app
from tests.test_agent import FakeLLM, assistant, call, seed_catalog


@pytest.mark.asyncio
async def test_followup_passes_history_and_rechecks_live_stock(user_client, db_session, monkeypatch):
    catalog, product = await seed_catalog(db_session)
    llm = FakeLLM([
        assistant(call("search_products", {"query": "HP laptop", "brand": "HP"})),
        assistant(content="I recommend HP Laptop."),
        assistant(call("get_product_stock", {"product_id": product.id})),
        assistant(content="Eight units available."),
    ])
    monkeypatch.setattr(agent_module, "OllamaClient", lambda: llm)

    first = await user_client.post("/api/v1/ai/agent", json={"message": "Find an HP laptop"})
    assert first.status_code == 200, first.text
    cid = first.json()["conversation_id"]
    second = await user_client.post("/api/v1/ai/agent", json={
        "conversation_id": cid, "message": "How many units of it are in stock?",
    })
    assert second.status_code == 200, second.text
    assert second.json()["conversation_id"] == cid
    assert second.json()["iterations"] == 2
    assert second.json()["tool_calls"][0]["result"]["data"]["stock"] == 8
    messages = llm.requests[2][0]
    assert messages[1:] == [
        {"role": "user", "content": "Find an HP laptop"},
        {"role": "assistant", "content": "I recommend HP Laptop."},
        {"role": "user", "content": "How many units of it are in stock?"},
    ]
    assert "Recheck live product" in messages[0]["content"]
    stored = (await user_client.get(f"/api/v1/ai/conversations/{cid}/messages")).json()
    assert [(m["role"], m["content"]) for m in stored] == [
        ("user", "Find an HP laptop"),
        ("assistant", "I recommend HP Laptop."),
        ("user", "How many units of it are in stock?"),
        ("assistant", "Eight units available."),
    ]


@pytest.mark.asyncio
async def test_new_conversation_does_not_reuse_previous_history(user_client, monkeypatch):
    llm = FakeLLM([assistant(content="First answer"), assistant(content="New answer")])
    monkeypatch.setattr(agent_module, "OllamaClient", lambda: llm)
    first = await user_client.post("/api/v1/ai/agent", json={"message": "First question"})
    second = await user_client.post("/api/v1/ai/agent", json={"message": "New question"})
    assert first.status_code == second.status_code == 200
    assert first.json()["conversation_id"] != second.json()["conversation_id"]
    assert llm.requests[1][0][1:] == [{"role": "user", "content": "New question"}]
    listing = await user_client.get("/api/v1/ai/conversations")
    assert {c["id"] for c in listing.json()} == {
        first.json()["conversation_id"], second.json()["conversation_id"]
    }


@pytest.mark.asyncio
async def test_sliding_window_excludes_old_turns_without_deleting(user_client, monkeypatch):
    monkeypatch.setattr(settings, "AGENT_HISTORY_TURNS", 2)
    llm = FakeLLM([assistant(content=f"Answer {n}") for n in range(1, 5)])
    monkeypatch.setattr(agent_module, "OllamaClient", lambda: llm)
    cid = None
    for n in range(1, 5):
        response = await user_client.post("/api/v1/ai/agent", json={
            "conversation_id": cid, "message": f"Question {n}",
        })
        assert response.status_code == 200, response.text
        cid = response.json()["conversation_id"]

    actual = [m["content"] for m in llm.requests[3][0][1:]]
    assert actual == ["Question 2", "Answer 2", "Question 3", "Answer 3", "Question 4"]
    history = (await user_client.get(f"/api/v1/ai/conversations/{cid}/messages")).json()
    assert len(history) == 8
    assert history[0]["content"] == "Question 1"
    page = (await user_client.get(f"/api/v1/ai/conversations/{cid}/messages", params={"limit": 2})).json()
    assert [m["content"] for m in page] == ["Question 4", "Answer 4"]
    older = (await user_client.get(
        f"/api/v1/ai/conversations/{cid}/messages", params={"limit": 2, "before_id": page[0]["id"]}
    )).json()
    assert [m["content"] for m in older] == ["Question 3", "Answer 3"]


@pytest.mark.asyncio
async def test_other_user_cannot_read_continue_or_delete(user_client, monkeypatch):
    llm = FakeLLM([assistant(content="Private answer")])
    monkeypatch.setattr(agent_module, "OllamaClient", lambda: llm)
    first = await user_client.post("/api/v1/ai/agent", json={"message": "Private question"})
    cid = first.json()["conversation_id"]

    async def other_user():
        return UserEntity(id=2, email="other@example.test", hashed_password="")

    app.dependency_overrides[get_current_user] = other_user
    assert (await user_client.get("/api/v1/ai/conversations")).json() == []
    assert (await user_client.get(f"/api/v1/ai/conversations/{cid}/messages")).status_code == 404
    assert (await user_client.delete(f"/api/v1/ai/conversations/{cid}")).status_code == 404
    forbidden = await user_client.post("/api/v1/ai/agent", json={"conversation_id": cid, "message": "Continue"})
    assert forbidden.status_code == 404
    assert len(llm.requests) == 1


@pytest.mark.asyncio
async def test_deleting_conversation_removes_messages(user_client, db_session, monkeypatch):
    llm = FakeLLM([assistant(content="Answer")])
    monkeypatch.setattr(agent_module, "OllamaClient", lambda: llm)
    first = await user_client.post("/api/v1/ai/agent", json={"message": "Hello"})
    cid = first.json()["conversation_id"]
    deleted = await user_client.delete(f"/api/v1/ai/conversations/{cid}")
    assert deleted.status_code == 204
    assert await db_session.scalar(select(func.count(ConversationMessage.id))) == 0
    assert await db_session.scalar(select(func.count(Conversation.id))) == 0
    assert (await user_client.post("/api/v1/ai/agent", json={
        "conversation_id": cid, "message": "Continue"
    })).status_code == 404
    assert len(llm.requests) == 1


@pytest.mark.asyncio
async def test_missing_conversation_and_spoofed_user_id(user_client, monkeypatch):
    llm = FakeLLM([])
    monkeypatch.setattr(agent_module, "OllamaClient", lambda: llm)
    result = await user_client.post("/api/v1/ai/agent", json={
        "conversation_id": str(uuid4()), "message": "Hello"
    })
    assert result.status_code == 404
    assert (await user_client.post("/api/v1/ai/agent", json={
        "message": "Hello", "user_id": 2
    })).status_code == 422
    assert not llm.requests


@pytest.mark.asyncio
async def test_failed_new_request_creates_no_conversation(user_client, db_session, monkeypatch):
    class FailingLLM:
        async def chat_with_tools(self, messages, tools):
            raise httpx.ReadTimeout("offline")

    monkeypatch.setattr(agent_module, "OllamaClient", FailingLLM)
    response = await user_client.post("/api/v1/ai/agent", json={"message": "Hello"})
    assert response.status_code == 503
    assert await db_session.scalar(select(func.count(Conversation.id))) == 0


@pytest.mark.asyncio
async def test_blocked_draft_is_not_saved(user_client, monkeypatch):
    llm = FakeLLM([assistant(content="Made-up policy [return_policy.md:99]")])
    monkeypatch.setattr(agent_module, "OllamaClient", lambda: llm)
    result = await user_client.post("/api/v1/ai/agent", json={"message": "Policy?"})
    assert result.status_code == 200
    assert result.json()["outcome"] == "invalid_citation"
    history = (await user_client.get(
        f"/api/v1/ai/conversations/{result.json()['conversation_id']}/messages"
    )).json()
    assert history[1]["content"] == result.json()["answer"]
    assert "Made-up" not in history[1]["content"]


@pytest.mark.asyncio
async def test_stale_turn_count_cannot_append(db_session):
    repository = ConversationRepository(db_session)
    conversation = await repository.create(1)
    # Two executions both loaded the initial version; the second is stale.
    stale = Conversation(id=conversation.id, user_id=1, turn_count=0)
    assert await repository.append_turn(conversation, "Q1", "A1")
    assert not await repository.append_turn(stale, "Q2", "A2")
    assert len(await repository.recent_messages(conversation.id, 10)) == 2
