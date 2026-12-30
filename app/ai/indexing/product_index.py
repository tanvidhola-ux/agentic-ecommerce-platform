"""Local semantic index. Product IDs link vectors back to the live SQL catalog."""
import hashlib
import json
from threading import RLock
from typing import Any, Mapping

from app.core.config import settings

from app.ai.indexing.embeddings import embedding_dimension
from app.ai.indexing import vector_store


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
        # Real product and document searches share a single resource bundle.
        # Tests can still construct an isolated index using explicit test doubles.
        self.resources = (
            vector_store.get_vector_resources()
            if model is None and client is None
            else vector_store.VectorResources(model=model, client=client)
        )
        self.model = self.resources.model
        self.client = self.resources.client
        self.lock = self.resources.lock
        self.collection = settings.QDRANT_COLLECTION
        self.model_name = self.resources.model_name

    def ensure_collection(self):
        from qdrant_client.models import Distance, VectorParams

        dimension = embedding_dimension(self.model)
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


def close_indexes() -> None:
    """Clear the cached product wrapper and close the shared vector resources."""
    global _index
    with _index_lock:
        _index = None
        vector_store.close_vector_resources()
