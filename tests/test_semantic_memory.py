"""Real SQLite Store with fake embeddings and simulated LLMs."""
import pytest

from app.ai.agent import service as agent_module
from app.ai.agent.tools.memory import search_memory, save_memory, forget_memory
from app.ai.agent.context import AgentContext
from langchain_core.utils.function_calling import convert_to_openai_tool
from app.ai.indexing import vector_store
from app.ai.memory.semantic_store import SemanticMemoryStore, memory_id
from app.auth.entities import UserEntity
from app.core.config import settings
from app.core.dependencies import get_current_user
from app.main import app
from tests.test_agent import FakeLLM, assistant, call, run_tool, FakeChatModel


KEY = "preferred_laptop_brand"


@pytest.mark.asyncio
async def test_empty_store_returns_no_records(memory_store):
    store = SemanticMemoryStore(memory_store)
    assert (await store.search(1, "laptop")) == []
    assert (await store.list_memories(1)) == []
    assert (await store.forget(1, KEY))["operation"] == "not_found"
    assert not vector_store.get_vector_resources().client.collection_exists(settings.QDRANT_MEMORY_COLLECTION)


@pytest.mark.asyncio
async def test_save_update_deduplicate_and_forget(test_semantic_index, memory_store):
    store = SemanticMemoryStore(memory_store)
    resources = vector_store.get_vector_resources()
    first = await store.save(1, KEY, "HP")
    assert first["operation"] == "added"
    mid = first["memory"]["memory_id"]
    before = resources.model.calls

    same = await store.save(1, KEY, "hp")
    assert same["operation"] == "unchanged"
    assert resources.model.calls == before

    changed = await store.save(1, KEY, "Dell")
    assert changed["operation"] == "updated"
    assert changed["memory"]["memory_id"] == mid
    assert resources.model.calls == before + 1
    assert [m["value"] for m in (await store.search(1, "laptop preference"))] == ["Dell"]
    assert len((await store.list_memories(1))) == 1

    assert (await store.forget(1, KEY))["operation"] == "deleted"
    assert (await store.search(1, "laptop")) == []
    assert (await store.forget(1, KEY))["operation"] == "not_found"


@pytest.mark.asyncio
async def test_semantic_search_ranks_and_isolates_owners(memory_store):
    store = SemanticMemoryStore(memory_store)
    await store.save(1, KEY, "HP")
    await store.save(1, "preferred_coffee_mug_material", "Ceramic")
    await store.save(2, KEY, "Dell")
    assert memory_id(1, KEY) != memory_id(2, KEY)
    assert (await store.search(1, "computer", limit=1))[0]["value"] == "HP"
    assert {m["value"] for m in (await store.search(1, "computer", limit=5))} == {"HP", "Ceramic"}
    assert [m["value"] for m in (await store.search(2, "computer"))] == ["Dell"]
    assert (await store.search(3, "computer")) == []
    assert (await store.forget(3, KEY))["operation"] == "not_found"
    await store.forget(1, KEY)
    assert [m["value"] for m in (await store.list_memories(2))] == ["Dell"]


@pytest.mark.asyncio
async def test_all_memory_tools_are_available_and_user_id_not_an_argument(memory_store):
    tools = [search_memory, save_memory, forget_memory]
    assert {t.name for t in tools} == {"search_memory", "save_memory", "forget_memory"}
    assert all("user_id" not in convert_to_openai_tool(t)["function"]["parameters"]["properties"] for t in tools)
    async def execute(name, args):
        return await run_tool(tools, name, args, AgentContext(user_id=1), memory_store)
    invalid = await execute("save_memory", {"key": KEY, "value": "HP", "user_id": 2})
    assert invalid["error"] == "invalid_arguments"
    invalid_key = await execute("save_memory", {"key": "Invalid Key", "value": "HP"})
    assert invalid_key["error"] == "invalid_arguments"
    assert await SemanticMemoryStore(memory_store).list_memories(1) == []
    saved = await execute("save_memory", {"key": KEY, "value": "HP"})
    assert saved["ok"] is True
    assert saved["data"]["operation"] == "added"
    assert await SemanticMemoryStore(memory_store).list_memories(2) == []


@pytest.mark.asyncio
async def test_agent_saves_then_recalls_across_independent_conversations(user_client, monkeypatch):
    llm = FakeLLM([
        assistant(call("save_memory", {"key": KEY, "value": "HP"})),
        assistant(content="I'll remember your HP preference."),
        assistant(call("search_memory", {"query": "laptop preferences"})),
        assistant(content="You prefer HP laptops."),
        assistant(call("save_memory", {"key": KEY, "value": "Dell"})),
        assistant(content="I'll remember your Dell preference."),
        assistant(call("forget_memory", {"key": KEY})),
        assistant(content="Your saved laptop preference was removed."),
    ])
    monkeypatch.setattr(agent_module, "OllamaClient", lambda: llm)
    save = await user_client.post("/api/v1/ai/agent", json={
        "message": "I always prefer HP laptops.",
    })
    assert save.status_code == 200, save.text
    saved = save.json()
    assert saved["tool_calls"][0]["result"]["data"]["operation"] == "added"

    recall = await user_client.post("/api/v1/ai/agent", json={
        "message": "What is my preferred laptop brand?",
    })
    assert recall.status_code == 200, recall.text
    recalled = recall.json()
    assert recalled["conversation_id"] != saved["conversation_id"]
    assert recalled["tool_calls"][0]["result"]["data"]["memories"][0]["value"] == "HP"
    assert llm.requests[2][0][1:] == [
        {"role": "user", "content": "What is my preferred laptop brand?"},
    ]

    update = await user_client.post("/api/v1/ai/agent", json={
        "message": "Actually, I prefer Dell laptops now.",
    })
    assert update.status_code == 200, update.text
    assert update.json()["tool_calls"][0]["result"]["data"]["operation"] == "updated"
    assert [m["value"] for m in (await user_client.get("/api/v1/ai/memories")).json()] == ["Dell"]

    forget = await user_client.post("/api/v1/ai/agent", json={
        "message": "Forget my laptop brand preference.",
    })
    assert forget.status_code == 200, forget.text
    assert forget.json()["tool_calls"][0]["result"]["data"]["operation"] == "deleted"
    assert (await user_client.get("/api/v1/ai/memories")).json() == []
    # Forgetting a preference does not erase the original chat.
    history = await user_client.get(f"/api/v1/ai/conversations/{saved['conversation_id']}/messages")
    assert history.json()[0]["content"] == "I always prefer HP laptops."


@pytest.mark.asyncio
async def test_memory_management_endpoints_isolate_users(user_client, memory_store):
    store = SemanticMemoryStore(memory_store)
    await store.save(1, KEY, "HP")
    await store.save(2, KEY, "Dell")
    result = await user_client.get("/api/v1/ai/memories")
    assert [m["value"] for m in result.json()] == ["HP"]
    assert (await user_client.delete(f"/api/v1/ai/memories/{KEY}")).json()["operation"] == "deleted"

    async def other_user():
        return UserEntity(id=2, email="other@example.test", hashed_password="")

    app.dependency_overrides[get_current_user] = other_user
    assert [m["value"] for m in (await user_client.get("/api/v1/ai/memories")).json()] == ["Dell"]


@pytest.mark.asyncio
async def test_memory_endpoints_require_authentication(client):
    assert (await client.get("/api/v1/ai/memories")).status_code == 401
    assert (await client.delete(f"/api/v1/ai/memories/{KEY}")).status_code == 401


@pytest.mark.asyncio
async def test_temporary_product_request_does_not_require_memory(user_client, monkeypatch):
    # Simulate a model choosing product search instead of memory.
    llm = FakeLLM([
        assistant(call("search_products", {"query": "laptop", "brand": "HP", "max_price": 60000})),
        assistant(content="Here are the matching products."),
    ])
    monkeypatch.setattr(agent_module, "OllamaClient", lambda: llm)
    response = await user_client.post("/api/v1/ai/agent", json={
        "message": "Find me an HP laptop under 60000.",
    })
    assert response.status_code == 200, response.text
    assert [t["name"] for t in response.json()["tool_calls"]] == ["search_products"]
    assert (await user_client.get("/api/v1/ai/memories")).json() == []
    prompt, tools = llm.requests[0]
    assert "temporary shopping requirement" in prompt[0]["content"]
    assert {"save_memory", "forget_memory", "search_memory"}.issubset(
        {t["function"]["name"] for t in tools}
    )


@pytest.mark.asyncio
async def test_persistent_store_reopens_and_forget_removes_vector(tmp_path, monkeypatch):
    from app.ai.memory.semantic_store import open_memory_store
    monkeypatch.setattr(settings, "AGENT_MEMORY_EMBEDDING_DIM", 3)
    path = str(tmp_path / "graph.sqlite")
    async with open_memory_store(path) as store:
        await store.setup()
        await SemanticMemoryStore(store).save(1, KEY, "HP")
    async with open_memory_store(path) as store:
        await store.setup()
        memory = SemanticMemoryStore(store)
        assert (await memory.search(1, "computer"))[0]["value"] == "HP"
        await memory.forget(1, KEY)
        assert await memory.search(1, "computer") == []
        async with store.conn.execute("SELECT COUNT(*) FROM store_vectors") as cursor:
            assert (await cursor.fetchone())[0] == 0


@pytest.mark.asyncio
async def test_legacy_memory_migration_does_not_resurrect_forgotten_preferences(memory_store):
    from qdrant_client.models import PointStruct
    from scripts.migrate_preferences import migrate_preferences

    resources = vector_store.get_vector_resources()
    name = settings.QDRANT_MEMORY_COLLECTION
    resources.ensure_collection(name)
    resources.client.upsert(name, [PointStruct(
        id=memory_id(1, KEY), vector=[0., 1., 0.],
        payload={"user_id": 1, "key": KEY, "value": "HP", "updated_at": "2026-12-31T10:00:00Z"},
    )])
    assert (await migrate_preferences(resources.client, memory_store))["copied"] == 1
    memory = SemanticMemoryStore(memory_store)
    assert (await memory.search(1, "computer"))[0]["value"] == "HP"
    await memory.forget(1, KEY)
    assert (await migrate_preferences(resources.client, memory_store))["already_migrated"]
    assert await memory.list_memories(1) == []
    assert resources.client.count(name).count == 1  # rollback backup untouched


@pytest.mark.asyncio
async def test_saver_and_store_share_one_database(tmp_path, monkeypatch):
    from app.ai.agent.graph import build_agent_graph
    from app.ai.agent.service import AgentService
    from app.ai.memory.semantic_store import open_memory_store
    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

    monkeypatch.setattr(settings, "AGENT_MEMORY_EMBEDDING_DIM", 3)
    path = str(tmp_path / "agent.sqlite")
    async with (AsyncSqliteSaver.from_conn_string(path) as saver,
                open_memory_store(path) as store):
        await saver.setup()
        await store.setup()
        graph = build_agent_graph(saver, store=store, model=FakeChatModel(delegate=FakeLLM([assistant(content="Hello")])))
        agent = AgentService(AgentContext(user_id=1), graph=graph)
        await agent.chat("Hi", thread_id="conversation-1")
        await SemanticMemoryStore(graph.store).save(1, KEY, "HP")
    async with (AsyncSqliteSaver.from_conn_string(path) as saver,
                open_memory_store(path) as store):
        await store.setup()
        graph = build_agent_graph(saver, store=store)
        snapshot = await graph.aget_state(AgentService.config("conversation-1"))
        assert snapshot.values["history"][1]["content"] == "Hello"
        assert (await SemanticMemoryStore(graph.store).search(1, "computer"))[0]["value"] == "HP"
        await graph.checkpointer.adelete_thread("conversation-1")
        assert (await SemanticMemoryStore(graph.store).list_memories(1))[0]["value"] == "HP"
