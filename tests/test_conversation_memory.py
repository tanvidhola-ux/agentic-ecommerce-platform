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
    assert await db_session.scalar(select(func.count(ConversationMessage.id))) == 0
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
        async def invoke(self, messages, *, tools=None, schema=None):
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
async def test_thread_claim_prevents_overlapping_requests(db_session):
    repository = ConversationRepository(db_session)
    conversation = await repository.create(1)
    cid = conversation.id
    assert await repository.claim_run(conversation, "first")
    assert not await repository.claim_run(conversation, "second")
    assert await repository.release_run(cid, "first", completed=True)
    await db_session.commit()
    conversation = await repository.get_owned(1, cid)
    assert await repository.claim_run(conversation, "second")
    assert not await repository.release_run(cid, "first")


@pytest.mark.asyncio
async def test_legacy_messages_are_migrated_and_new_turns_not_duplicated(user_client, db_session, monkeypatch):
    repository = ConversationRepository(db_session)
    conversation = await repository.create(1)
    cid = conversation.id
    db_session.add_all([
        ConversationMessage(conversation_id=cid, role="user", content="Old question"),
        ConversationMessage(conversation_id=cid, role="assistant", content="Old answer"),
    ])
    await db_session.commit()
    llm = FakeLLM([assistant(content="New answer")])
    monkeypatch.setattr(agent_module, "OllamaClient", lambda: llm)
    path = f"/api/v1/ai/conversations/{cid}/messages"
    assert len((await user_client.get(path)).json()) == 2
    result = await user_client.post("/api/v1/ai/agent", json={"conversation_id": cid, "message": "New question"})
    assert result.status_code == 200, result.text
    assert [m["content"] for m in (await user_client.get(path)).json()] == [
        "Old question", "Old answer", "New question", "New answer",
    ]
    assert [m["content"] for m in llm.requests[0][0][1:]] == ["Old question", "Old answer", "New question"]
    assert await db_session.scalar(select(func.count(ConversationMessage.id))) == 2
    from app.ai.router import get_agent_graph
    graph = app.dependency_overrides[get_agent_graph]()
    from app.ai.agent.service import AgentService
    checkpoint = await graph.aget_state(AgentService.config(cid))
    assert len(checkpoint.values["history"]) == 4
    assert checkpoint.values["messages"] == []


@pytest.mark.asyncio
async def test_failed_followup_has_no_visible_draft_and_can_retry(user_client, monkeypatch):
    llm = FakeLLM([assistant(content="First answer")])
    monkeypatch.setattr(agent_module, "OllamaClient", lambda: llm)
    first = await user_client.post("/api/v1/ai/agent", json={"message": "First question"})
    cid = first.json()["conversation_id"]

    class FailingLLM:
        async def invoke(self, messages, *, tools=None, schema=None):
            raise httpx.ReadTimeout("offline")

    monkeypatch.setattr(agent_module, "OllamaClient", FailingLLM)
    second = await user_client.post("/api/v1/ai/agent", json={"conversation_id": cid, "message": "Failed question"})
    assert second.status_code == 503
    path = f"/api/v1/ai/conversations/{cid}/messages"
    assert [m["content"] for m in (await user_client.get(path)).json()] == ["First question", "First answer"]
    llm = FakeLLM([assistant(content="Retry answer")])
    monkeypatch.setattr(agent_module, "OllamaClient", lambda: llm)
    third = await user_client.post("/api/v1/ai/agent", json={"conversation_id": cid, "message": "Retry question"})
    assert third.status_code == 200, third.text
    assert [m["content"] for m in (await user_client.get(path)).json()] == [
        "First question", "First answer", "Retry question", "Retry answer",
    ]


@pytest.mark.asyncio
async def test_checkpoint_history_survives_restart_and_can_be_deleted(user_client, monkeypatch, tmp_path, memory_store):
    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
    from app.ai.agent.graph import build_agent_graph
    from app.ai.router import get_agent_graph
    from app.ai.agent.service import AgentService
    path = str(tmp_path / "checkpoint.sqlite")
    llm = FakeLLM([assistant(content="First answer"), assistant(content="Second answer")])
    monkeypatch.setattr(agent_module, "OllamaClient", lambda: llm)
    async with AsyncSqliteSaver.from_conn_string(path) as saver:
        graph = build_agent_graph(saver, store=memory_store)
        app.dependency_overrides[get_agent_graph] = lambda: graph
        first = await user_client.post("/api/v1/ai/agent", json={"message": "First question"})
        assert first.status_code == 200, first.text
        cid = first.json()["conversation_id"]
    async with AsyncSqliteSaver.from_conn_string(path) as saver:
        graph = build_agent_graph(saver, store=memory_store)
        app.dependency_overrides[get_agent_graph] = lambda: graph
        second = await user_client.post("/api/v1/ai/agent", json={"conversation_id": cid, "message": "Second question"})
        assert second.status_code == 200, second.text
        assert [m["content"] for m in llm.requests[1][0][1:]] == ["First question", "First answer", "Second question"]
        assert len((await graph.aget_state(AgentService.config(cid))).values["history"]) == 4
        assert (await user_client.delete(f"/api/v1/ai/conversations/{cid}")).status_code == 204
        assert not (await graph.aget_state(AgentService.config(cid))).values


@pytest.mark.asyncio
async def test_completed_legacy_graph_checkpoint_is_compatible(tmp_path):
    """The old graph stored history in the same channel and thread ID."""
    from typing import TypedDict
    from langgraph.graph import StateGraph, START, END, MessagesState
    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
    from app.ai.agent.context import AgentContext
    from app.ai.agent.graph import build_agent_graph
    from app.ai.agent.service import AgentService
    from tests.test_agent import FakeChatModel

    class OldState(MessagesState):
        history: list[dict]
        question: str
        iterations: int
        answer: str
        outcome: str
        tool_calls: list[dict]
        approval: dict | None

    def finish(state):
        return {"history": [
            {"id": 1, "role": "user", "content": "Old question", "created_at": "2026-12-31T12:00:00+00:00"},
            {"id": 2, "role": "assistant", "content": "Old answer", "created_at": "2026-12-31T12:00:00+00:00"},
        ]}

    path = str(tmp_path / "old.sqlite")
    config = AgentService.config("existing-conversation")
    async with AsyncSqliteSaver.from_conn_string(path) as saver:
        builder = StateGraph(OldState)
        builder.add_node("finish", finish)
        builder.add_edge(START, "finish")
        builder.add_edge("finish", END)
        legacy = builder.compile(checkpointer=saver)
        await legacy.ainvoke({"messages": [], "history": [], "question": "Old question",
                              "iterations": 1, "answer": "Old answer", "outcome": "answered",
                              "tool_calls": [], "approval": None}, config)
    async with AsyncSqliteSaver.from_conn_string(path) as saver:
        llm = FakeLLM([assistant(content="New answer")])
        graph = build_agent_graph(saver, model=FakeChatModel(delegate=llm))
        agent = AgentService(AgentContext(user_id=1), graph=graph)
        old = (await graph.aget_state(config)).values["history"]
        await agent.chat("New question", history=[{"role": m["role"], "content": m["content"]} for m in old],
                         thread_id="existing-conversation", transcript=old)
        current = (await graph.aget_state(config)).values["history"]
        assert [m["content"] for m in current] == ["Old question", "Old answer", "New question", "New answer"]
