"""In-memory Qdrant and simulated LLMs; no downloads or Ollama required."""
import pytest

from app.ai.agent import service as agent_module
from app.ai.agent.tools.executor import ToolExecutor
from app.ai.agent.tools.memory import register_memory_tools
from app.ai.agent.tools.registry import ToolRegistry
from app.ai.indexing import vector_store
from app.ai.memory.semantic_store import SemanticMemoryStore, memory_id
from app.auth.entities import UserEntity
from app.core.config import settings
from app.core.dependencies import get_current_user
from app.main import app
from tests.test_agent import FakeLLM, assistant, call


KEY = "preferred_laptop_brand"


def test_empty_store_is_lazy():
    store = SemanticMemoryStore()
    assert store.search(1, "laptop") == []
    assert store.list_memories(1) == []
    assert store.forget(1, KEY)["operation"] == "not_found"
    assert not vector_store.get_vector_resources().client.collection_exists(store.collection)


def test_save_update_deduplicate_and_forget(test_semantic_index):
    store = SemanticMemoryStore()
    resources = vector_store.get_vector_resources()
    first = store.save(1, KEY, "HP")
    assert first["operation"] == "added"
    mid = first["memory"]["memory_id"]
    before = resources.model.calls

    same = store.save(1, KEY, "hp")
    assert same["operation"] == "unchanged"
    assert resources.model.calls == before

    changed = store.save(1, KEY, "Dell")
    assert changed["operation"] == "updated"
    assert changed["memory"]["memory_id"] == mid
    assert resources.model.calls == before + 1
    assert [m["value"] for m in store.search(1, "laptop preference")] == ["Dell"]
    assert len(store.list_memories(1)) == 1

    assert store.forget(1, KEY)["operation"] == "deleted"
    assert store.search(1, "laptop") == []
    assert store.forget(1, KEY)["operation"] == "not_found"


def test_semantic_search_ranks_and_isolates_owners():
    store = SemanticMemoryStore()
    store.save(1, KEY, "HP")
    store.save(1, "preferred_coffee_mug_material", "Ceramic")
    store.save(2, KEY, "Dell")
    assert memory_id(1, KEY) != memory_id(2, KEY)
    assert store.search(1, "computer", limit=1)[0]["value"] == "HP"
    assert {m["value"] for m in store.search(1, "computer", limit=5)} == {"HP", "Ceramic"}
    assert [m["value"] for m in store.search(2, "computer")] == ["Dell"]
    assert store.search(3, "computer") == []
    assert store.forget(3, KEY)["operation"] == "not_found"
    store.forget(1, KEY)
    assert [m["value"] for m in store.list_memories(2)] == ["Dell"]


def test_memory_collection_is_separate(monkeypatch):
    monkeypatch.setattr(settings, "QDRANT_MEMORY_COLLECTION", settings.QDRANT_COLLECTION)
    with pytest.raises(ValueError, match="must differ"):
        SemanticMemoryStore().save(1, KEY, "HP")


@pytest.mark.asyncio
async def test_all_memory_tools_are_available_and_user_id_not_an_argument():
    registry = ToolRegistry()
    register_memory_tools(registry, user_id=1)
    executor = ToolExecutor(registry)
    assert {t["function"]["name"] for t in registry.schemas()} == {"search_memory", "save_memory", "forget_memory"}
    invalid = await executor.execute("save_memory", {"key": KEY, "value": "HP", "user_id": 2})
    assert invalid["error"] == "invalid_arguments"
    invalid_key = await executor.execute("save_memory", {"key": "Invalid Key", "value": "HP"})
    assert invalid_key["error"] == "invalid_arguments"
    assert SemanticMemoryStore().list_memories(1) == []
    saved = await executor.execute("save_memory", {"key": KEY, "value": "HP"})
    assert saved["ok"] is True
    assert saved["data"]["operation"] == "added"
    assert SemanticMemoryStore().list_memories(2) == []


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
async def test_memory_management_endpoints_isolate_users(user_client):
    store = SemanticMemoryStore()
    store.save(1, KEY, "HP")
    store.save(2, KEY, "Dell")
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
