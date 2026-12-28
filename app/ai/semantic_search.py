# app/ai/semantic_search.py
from typing import List, Optional, Dict, Any
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, VectorParams, PointStruct, Filter, FieldCondition, Range
from sentence_transformers import SentenceTransformer
from app.core.events import event_bus

async def handle_product_upserted(payload: Dict[str, Any]) -> None:
    index_products([payload])

def register_ai_subscribers() -> None:
    event_bus.subscribe("product_upserted", handle_product_upserted)


COLLECTION_NAME = "ecommerce_products"

# Singleton embedding model & Qdrant local disk client
_model = SentenceTransformer("all-MiniLM-L6-v2")
_qdrant = QdrantClient(path="./qdrant_data")


def ensure_collection():
    collections = [c.name for c in _qdrant.get_collections().collections]
    if COLLECTION_NAME not in collections:
        _qdrant.create_collection(
            collection_name=COLLECTION_NAME,
            vectors_config=VectorParams(size=384, distance=Distance.COSINE),
        )


def index_products(products: List[Dict[str, Any]]) -> int:
    """Embeds product name + description + attributes and upserts into Qdrant."""
    ensure_collection()
    points = []
    for p in products:
        text = f"{p['name']}. {p.get('description', '')}. Brand: {p.get('brand', '')}. Specs: {p.get('attributes', {})}"
        vector = _model.encode(text).tolist()
        points.append(
            PointStruct(
                id=p["id"],
                vector=vector,
                payload={
                    "id": p["id"],
                    "name": p["name"],
                    "slug": p["slug"],
                    "price": float(p["price"]),
                    "stock": int(p["stock"]),
                    "brand": p.get("brand"),
                    "description": p.get("description"),
                },
            )
        )
    if points:
        _qdrant.upsert(collection_name=COLLECTION_NAME, points=points)
    return len(points)


def semantic_search_products(
    query: str, max_price: Optional[float] = None, limit: int = 5
) -> List[Dict[str, Any]]:
    """Searches Qdrant by meaning, with optional Filtered HNSW on price!"""
    ensure_collection()
    query_vector = _model.encode(query).tolist()

    qdrant_filter = None
    if max_price is not None:
        qdrant_filter = Filter(
            must=[FieldCondition(key="price", range=Range(lte=max_price))]
        )

    hits = _qdrant.query_points(
        collection_name=COLLECTION_NAME,
        query=query_vector,
        query_filter=qdrant_filter,
        limit=limit,
    ).points

    return [
        {"score": round(hit.score, 4), **hit.payload}
        for hit in hits
    ]
