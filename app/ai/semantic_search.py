"""Local semantic index. Product IDs link vectors back to the live SQL catalog."""
import hashlib
import json
import logging
from threading import RLock
from typing import Any, Mapping

from starlette.concurrency import run_in_threadpool
from app.core.config import settings
from app.core.events import event_bus

logger = logging.getLogger(__name__)


def product_text(product: Mapping[str, Any]) -> str:
    """Stable representation; price and inventory are intentionally excluded."""
    parts = [str(product["name"])]
    for label, key in (("Brand", "brand"), ("Description", "description")):
        if product.get(key):
            parts.append(f"{label}: {product[key]}")
    if product.get("attributes"):
        parts.append("Specifications: " + json.dumps(
            product["attributes"], sort_keys=True, ensure_ascii=False, default=str
        ))
    return ". ".join(parts)


class QdrantSemanticIndex:
    """MiniLM (or configured model) + Qdrant, with injectable test doubles."""

    def __init__(self, model=None, client=None):
        if model is None:
            from sentence_transformers import SentenceTransformer
            model = SentenceTransformer(settings.EMBEDDING_MODEL)
        if client is None:
            from qdrant_client import QdrantClient
            client = (
                QdrantClient(url=settings.QDRANT_URL)
                if settings.QDRANT_URL
                else QdrantClient(path=settings.QDRANT_PATH)
            )
        self.model = model
        self.client = client
        self.collection = settings.QDRANT_COLLECTION
        self.model_name = settings.EMBEDDING_MODEL
        self.lock = RLock()

    def ensure_collection(self):
        from qdrant_client.models import Distance, VectorParams

        dimension = self.model.get_sentence_embedding_dimension()
        if dimension is None:
            raise RuntimeError("Embedding model did not report its dimension")
        if not self.client.collection_exists(self.collection):
            self.client.create_collection(
                collection_name=self.collection,
                vectors_config=VectorParams(size=dimension, distance=Distance.COSINE),
            )
        config = self.client.get_collection(self.collection).config.params.vectors
        if not isinstance(config, VectorParams) or (
            config.size != dimension or config.distance != Distance.COSINE
        ):
            raise RuntimeError("Vector collection configuration does not match the embedding model.")

    def upsert(self, products: list[Mapping[str, Any]]) -> int:
        """Batch encode only new or changed semantic content."""
        from qdrant_client.models import PointStruct

        if not products:
            return 0
        with self.lock:
            self.ensure_collection()
            ids = [int(p["id"]) for p in products]
            existing = {
                point.id: point.payload or {}
                for point in self.client.retrieve(
                    collection_name=self.collection, ids=ids,
                    with_payload=True, with_vectors=False,
                )
            }
            changed = []
            for p, product_id in zip(products, ids):
                text = product_text(p)
                digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
                old = existing.get(product_id, {})
                if old.get("text_hash") != digest or old.get("embedding_model") != self.model_name:
                    changed.append((product_id, text, digest))
            if changed:
                vectors = self.model.encode(
                    [text for _, text, _ in changed],
                    normalize_embeddings=True,
                    batch_size=32,
                )
                self.client.upsert(
                    collection_name=self.collection,
                    points=[
                        PointStruct(
                            id=product_id, vector=vector.tolist(),
                            payload={"text_hash": digest, "embedding_model": self.model_name},
                        )
                        for (product_id, _, digest), vector in zip(changed, vectors)
                    ],
                    wait=True,
                )
            return len(changed)

    def delete(self, product_id: int) -> None:
        from qdrant_client.models import PointIdsList

        with self.lock:
            if self.client.collection_exists(self.collection):
                self.client.delete(
                    collection_name=self.collection,
                    points_selector=PointIdsList(points=[product_id]),
                    wait=True,
                )

    def reconcile(self, products: list[Mapping[str, Any]]) -> int:
        """Offline catalog rebuild: index current products and remove orphan points."""
        with self.lock:
            self.ensure_collection()
            for start in range(0, len(products), 128):
                self.upsert(products[start:start + 128])
            current_ids = {int(p["id"]) for p in products}
            offset = None
            stale = []
            while True:
                points, offset = self.client.scroll(
                    collection_name=self.collection, offset=offset,
                    limit=256, with_payload=False, with_vectors=False,
                )
                stale.extend(p.id for p in points if p.id not in current_ids)
                if offset is None:
                    break
            if stale:
                from qdrant_client.models import PointIdsList
                for start in range(0, len(stale), 256):
                    self.client.delete(
                        collection_name=self.collection,
                        points_selector=PointIdsList(points=stale[start:start + 256]),
                        wait=True,
                    )
            return len(products)

    def search(self, query: str, allowed_ids: list[int], limit: int,
               min_score: float | None = None) -> list[tuple[int, float]]:
        """Rank only SQL-approved product IDs; return IDs and relevance, not prices."""
        from qdrant_client.models import FieldCondition, Filter, HasIdCondition, MatchValue

        if not allowed_ids:
            return []
        with self.lock:
            self.ensure_collection()
            vector = self.model.encode(query, normalize_embeddings=True).tolist()
            hits = self.client.query_points(
                collection_name=self.collection,
                query=vector,
                query_filter=Filter(must=[
                    HasIdCondition(has_id=allowed_ids),
                    FieldCondition(key="embedding_model", match=MatchValue(value=self.model_name)),
                ]),
                limit=limit,
                score_threshold=min_score,
                with_payload=False,
            ).points
            return [(int(hit.id), float(hit.score)) for hit in hits]


_index = None
_index_lock = RLock()


def get_index() -> QdrantSemanticIndex:
    """Lazy creation prevents model downloads or disk locks during app import."""
    global _index
    with _index_lock:
        if _index is None:
            _index = QdrantSemanticIndex()
        return _index


async def handle_product_upserted(payload: dict[str, Any]) -> None:
    try:
        await run_in_threadpool(lambda: get_index().upsert([payload]))
    except Exception:
        # Catalog write has already committed. Do not report it as failed.
        logger.exception("Product %s indexing failed; reconcile the index", payload.get("id"))


async def handle_product_deleted(payload: dict[str, Any]) -> None:
    try:
        await run_in_threadpool(lambda: get_index().delete(int(payload["id"])))
    except Exception:
        logger.exception("Product %s index deletion failed; reconcile the index", payload.get("id"))


def register_ai_subscribers() -> None:
    event_bus.subscribe("product_upserted", handle_product_upserted)
    event_bus.subscribe("product_deleted", handle_product_deleted)
