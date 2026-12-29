import hashlib
from uuid import uuid5, NAMESPACE_URL

from qdrant_client.models import (
    Distance, VectorParams, PointStruct, PointIdsList,
    FieldCondition, Filter, MatchValue,
)

from app.core.config import settings
from app.ai.indexing.embeddings import embedding_dimension
from app.ai.indexing import vector_store


def content_hash(text):

    return hashlib.sha256(
        text.encode("utf-8")
    ).hexdigest()


def index_chunks(chunks):

    if not chunks:
        raise ValueError("No document chunks found")

    resources = vector_store.get_vector_resources()

    model = resources.model
    client = resources.client

    collection = settings.QDRANT_KNOWLEDGE_COLLECTION

    if collection == settings.QDRANT_COLLECTION:
        raise ValueError("Collection names must differ")

    model_name = resources.model_name

    with resources.lock:

        dimension = embedding_dimension(model)
        if dimension is None:
            raise RuntimeError("Embedding model did not report its dimension")

        if not client.collection_exists(collection):

            client.create_collection(
                collection_name=collection,
                vectors_config=VectorParams(
                    size=dimension,
                    distance=Distance.COSINE
                )
            )

        config = client.get_collection(
            collection
        ).config.params.vectors

        if (
            not isinstance(config, VectorParams)
            or config.size != dimension
            or config.distance != Distance.COSINE
        ):
            raise ValueError("Incompatible vector collection")

        # 1. Fetch existing indexed chunks
        existing = {}
        offset = None

        while True:

            points, offset = client.scroll(
                collection_name=collection,
                limit=100,
                offset=offset,
                with_payload=True,
                with_vectors=False
            )

            for point in points:
                existing[str(point.id)] = point.payload or {}

            if offset is None:
                break

        # 2. Identify new and modified chunks
        changed = []
        current_ids = set()

        for chunk in chunks:

            point_id = str(
                uuid5(NAMESPACE_URL, chunk["chunk_id"])
            )

            current_ids.add(point_id)

            text = chunk["section"] + "\n" + chunk["text"]

            digest = content_hash(text)

            old = existing.get(point_id, {})

            if (
                old.get("text_hash") != digest
                or old.get("embedding_model") != model_name
            ):
                changed.append(
                    (point_id, chunk, text, digest)
                )

        # 3. Embed only changed chunks
        if changed:

            vectors = model.encode(
                [item[2] for item in changed],
                normalize_embeddings=True,
                batch_size=32
            )

            points = [
                PointStruct(
                    id=point_id,
                    vector=vector.tolist(),
                    payload={
                        **chunk,
                        "text_hash": digest,
                        "embedding_model": model_name
                    }
                )
                for (point_id, chunk, _, digest), vector
                in zip(changed, vectors)
            ]

            client.upsert(
                collection_name=collection,
                points=points,
                wait=True
            )

        # 4. Remove deleted chunks
        stale_ids = set(existing) - current_ids

        if stale_ids:

            client.delete(
                collection_name=collection,
                points_selector=PointIdsList(
                    points=list(stale_ids)
                ),
                wait=True
            )

    return {
        "total": len(chunks),
        "embedded": len(changed),
        "unchanged": len(chunks) - len(changed),
        "deleted": len(stale_ids)
    }


def search_documents(query, limit=3):

    resources = vector_store.get_vector_resources()

    model = resources.model
    client = resources.client

    collection = settings.QDRANT_KNOWLEDGE_COLLECTION

    if collection == settings.QDRANT_COLLECTION:
        raise ValueError("Collection names must differ")

    with resources.lock:

        if not client.collection_exists(collection):
            raise RuntimeError("Index the knowledge base first")

        query_vector = model.encode(
            query,
            normalize_embeddings=True
        ).tolist()

        results = client.query_points(
            collection_name=collection,
            query=query_vector,
            query_filter=Filter(must=[
                FieldCondition(
                    key="embedding_model",
                    match=MatchValue(value=resources.model_name),
                )
            ]),
            limit=limit,
            with_payload=True
        ).points

    return [
        {
            **hit.payload,
            "score": float(hit.score)
        }
        for hit in results
    ]
