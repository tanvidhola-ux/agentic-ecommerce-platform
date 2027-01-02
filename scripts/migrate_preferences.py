"""One-time, non-destructive migration of legacy Qdrant preferences.

Stop the API before running. Keep the original Qdrant collection as a backup.
Do not rerun an import after customers have started using the new store.
"""
import asyncio

from app.ai.agent.tools.memory import SaveMemoryArguments
from app.ai.indexing import vector_store
from app.ai.memory.semantic_store import (
    namespace, memory_id, open_memory_store,
)
from app.core.config import settings

MARKER = ("migration",)
KEY = "qdrant_preferences_v1"


async def migrate_preferences(client, store):
    if await store.aget(MARKER, KEY):
        return {"already_migrated": True, "copied": 0, "existing": 0}

    collection = settings.QDRANT_MEMORY_COLLECTION
    if collection in {settings.QDRANT_COLLECTION, settings.QDRANT_KNOWLEDGE_COLLECTION}:
        raise ValueError("Legacy preferences must be in their own Qdrant collection.")

    copied, existing = 0, 0
    if client.collection_exists(collection):
        offset = None
        while True:
            points, offset = client.scroll(
                collection, offset=offset, limit=128, with_payload=True, with_vectors=False,
            )
            for point in points:
                payload = point.payload
                user_id = payload["user_id"]
                args = SaveMemoryArguments(key=payload["key"], value=payload["value"])
                if type(user_id) is not int or user_id <= 0 or str(point.id) != memory_id(user_id, args.key):
                    raise ValueError("Unexpected legacy memory ID or owner; inspect the backup.")
                ns = namespace(user_id)
                if await store.aget(ns, args.key):
                    existing += 1
                    continue
                value = {
                    "value": args.value,
                    "content": f"{args.key.replace('_', ' ')}: {args.value}",
                    "updated_at": payload["updated_at"],
                    "embedding_model": settings.EMBEDDING_MODEL,
                }
                await store.aput(ns, args.key, value)
                saved = await store.aget(ns, args.key)
                if not saved or saved.value != value:
                    raise RuntimeError("Memory migration could not be verified.")
                copied += 1
            if offset is None:
                break
    # A completed import must never resurrect a preference forgotten later.
    await store.aput(MARKER, KEY, {"completed": True}, index=False)
    return {"already_migrated": False, "copied": copied, "existing": existing}


async def main():
    try:
        # Existing Qdrant client and shared embedding model, only during import.
        client = vector_store.get_vector_resources().client
        async with open_memory_store(settings.AGENT_CHECKPOINT_PATH) as store:
            await store.setup()
            print(await migrate_preferences(client, store))
    finally:
        vector_store.close_vector_resources()


if __name__ == "__main__":
    asyncio.run(main())
