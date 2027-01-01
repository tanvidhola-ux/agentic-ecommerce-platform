"""Long-term shopping preferences in Qdrant; no SQL copy."""
from datetime import datetime, timezone
from uuid import NAMESPACE_URL, uuid5

from qdrant_client.models import FieldCondition, Filter, MatchValue, PointIdsList, PointStruct

from app.ai.indexing import vector_store
from app.core.config import settings


def memory_id(user_id: int, key: str) -> str:
    return str(uuid5(NAMESPACE_URL, f"memory:{user_id}:{key}"))


class SemanticMemoryStore:
    """Reuse the existing embedding model, Qdrant client and resource lock."""

    @property
    def collection(self) -> str:
        name = settings.QDRANT_MEMORY_COLLECTION
        if name in {settings.QDRANT_COLLECTION, settings.QDRANT_KNOWLEDGE_COLLECTION}:
            raise ValueError("The memory collection must differ from product and policy collections.")
        return name

    @staticmethod
    def _owner_filter(user_id: int, model_name: str | None = None) -> Filter:
        conditions = [FieldCondition(key="user_id", match=MatchValue(value=user_id))]
        if model_name is not None:
            conditions.append(FieldCondition(
                key="embedding_model", match=MatchValue(value=model_name)
            ))
        return Filter(must=conditions)

    def _get_owned(self, client, collection, user_id, key):
        points = client.retrieve(collection, ids=[memory_id(user_id, key)], with_payload=True)
        if not points:
            return None
        point = points[0]
        # Check ownership even for a deterministic point ID.
        if point.payload.get("user_id") != user_id or point.payload.get("key") != key:
            raise ValueError("Memory point ownership mismatch")
        return point

    @staticmethod
    def _record(point):
        payload = point.payload
        return {
            "memory_id": str(point.id),
            "key": payload["key"],
            "value": payload["value"],
            "updated_at": payload["updated_at"],
        }

    def save(self, user_id: int, key: str, value: str) -> dict:
        collection = self.collection
        resources = vector_store.get_vector_resources()
        with resources.lock:
            resources.ensure_collection(collection)
            client = resources.client
            old = self._get_owned(client, collection, user_id, key)
            if old and (
                old.payload["value"].casefold() == value.casefold()
                and old.payload["embedding_model"] == resources.model_name
            ):
                return {"operation": "unchanged", "memory": self._record(old)}

            # The key gives context to short values such as "HP" or "Black".
            text = f"{key.replace('_', ' ')}: {value}"
            vector = resources.model.encode(text, normalize_embeddings=True).tolist()
            now = datetime.now(timezone.utc).isoformat()
            point = PointStruct(
                id=memory_id(user_id, key),
                vector=vector,
                payload={
                    "user_id": user_id,
                    "key": key,
                    "value": value,
                    "content": text,
                    "embedding_model": resources.model_name,
                    "created_at": old.payload["created_at"] if old else now,
                    "updated_at": now,
                },
            )
            client.upsert(collection, points=[point], wait=True)
            return {
                "operation": "updated" if old else "added",
                "memory": self._record(point),
            }

    def search(self, user_id: int, query: str, limit: int = 3) -> list[dict]:
        collection = self.collection
        resources = vector_store.get_vector_resources()
        with resources.lock:
            client = resources.client
            if not client.collection_exists(collection):
                return []
            resources.ensure_collection(collection)
            vector = resources.model.encode(query, normalize_embeddings=True).tolist()
            hits = client.query_points(
                collection_name=collection,
                query=vector,
                query_filter=self._owner_filter(user_id, resources.model_name),
                limit=limit,
                with_payload=True,
            ).points
            return [{**self._record(hit), "score": float(hit.score)} for hit in hits]

    def forget(self, user_id: int, key: str) -> dict:
        collection = self.collection
        resources = vector_store.get_vector_resources()
        with resources.lock:
            client = resources.client
            if not client.collection_exists(collection):
                return {"operation": "not_found", "key": key}
            old = self._get_owned(client, collection, user_id, key)
            if old is None:
                return {"operation": "not_found", "key": key}
            client.delete(collection, points_selector=PointIdsList(points=[old.id]), wait=True)
            return {"operation": "deleted", "key": key}

    def list_memories(self, user_id: int, limit: int = 100) -> list[dict]:
        """Inspect records directly, including memories indexed by an older model."""
        collection = self.collection
        resources = vector_store.get_vector_resources()
        with resources.lock:
            client = resources.client
            if not client.collection_exists(collection):
                return []
            points, _ = client.scroll(
                collection_name=collection,
                scroll_filter=self._owner_filter(user_id),
                limit=limit,
                with_payload=True,
                with_vectors=False,
            )
            return [self._record(point) for point in points]
