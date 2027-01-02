"""Long-term preferences stored by LangGraph, scoped to the authenticated user."""
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from uuid import NAMESPACE_URL, uuid5

from langchain_core.embeddings import Embeddings
from langgraph.store.base import BaseStore
from langgraph.store.sqlite.aio import AsyncSqliteStore
from starlette.concurrency import run_in_threadpool

from app.ai.indexing import vector_store
from app.ai.indexing.embeddings import embedding_dimension
from app.core.config import settings


def memory_id(user_id: int, key: str) -> str:
    return str(uuid5(NAMESPACE_URL, f"memory:{user_id}:{key}"))


def namespace(user_id: int) -> tuple[str, ...]:
    return ("users", str(user_id), "preferences")


class MemoryEmbeddings(Embeddings):
    """Adapt our existing lazy MiniLM instance to LangChain's embedding interface."""

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        resources = vector_store.get_vector_resources()
        with resources.lock:
            if embedding_dimension(resources.model) != settings.AGENT_MEMORY_EMBEDDING_DIM:
                raise ValueError("Set AGENT_MEMORY_EMBEDDING_DIM to the embedding model dimension.")
            return resources.model.encode(texts, normalize_embeddings=True).tolist()

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        return await run_in_threadpool(self.embed_documents, texts)

    async def aembed_query(self, text: str) -> list[float]:
        return await run_in_threadpool(self.embed_query, text)


@asynccontextmanager
async def open_memory_store(path: str):
    async with AsyncSqliteStore.from_conn_string(
        path,
        index={
            "dims": settings.AGENT_MEMORY_EMBEDDING_DIM,
            "embed": MemoryEmbeddings(),
            "text_fields": ["content"],
        },
    ) as store:
        # LangGraph's vector table has ON DELETE CASCADE. SQLite only enforces
        # it when foreign keys are enabled on this connection.
        await store.conn.execute("PRAGMA foreign_keys = ON")
        yield store


class SemanticMemoryStore:
    """Small adapter for our existing tool/API response contract; no custom vector index."""

    def __init__(self, store: BaseStore):
        self.store = store

    @staticmethod
    def record(user_id, item):
        return {
            "memory_id": memory_id(user_id, item.key),
            "key": item.key,
            "value": item.value["value"],
            "updated_at": item.value["updated_at"],
        }

    async def save(self, user_id: int, key: str, value: str) -> dict:
        ns = namespace(user_id)
        old = await self.store.aget(ns, key)
        if (old and old.value["value"].casefold() == value.casefold()
                and old.value.get("embedding_model") == settings.EMBEDDING_MODEL):
            return {"operation": "unchanged", "memory": self.record(user_id, old)}
        now = datetime.now(timezone.utc).isoformat()
        await self.store.aput(ns, key, {
            "value": value,
            "content": f"{key.replace('_', ' ')}: {value}",
            "updated_at": now,
            "embedding_model": settings.EMBEDDING_MODEL,
        })
        item = await self.store.aget(ns, key)
        return {"operation": "updated" if old else "added", "memory": self.record(user_id, item)}

    async def search(self, user_id: int, query: str, limit: int = 3) -> list[dict]:
        hits = await self.store.asearch(namespace(user_id), query=query, limit=limit,
                                       filter={"embedding_model": settings.EMBEDDING_MODEL})
        return [{**self.record(user_id, hit), "score": hit.score} for hit in hits]

    async def forget(self, user_id: int, key: str) -> dict:
        ns = namespace(user_id)
        if await self.store.aget(ns, key) is None:
            return {"operation": "not_found", "key": key}
        await self.store.adelete(ns, key)
        return {"operation": "deleted", "key": key}

    async def list_memories(self, user_id: int, limit: int = 100) -> list[dict]:
        items = await self.store.asearch(namespace(user_id), limit=limit)
        return [self.record(user_id, item) for item in items]
