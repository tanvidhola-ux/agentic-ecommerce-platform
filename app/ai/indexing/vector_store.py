"""One lazy Qdrant client, embedding model and lock per application process."""
from threading import RLock

from app.ai.indexing.embeddings import embedding_dimension, load_embedding_model
from app.core.config import settings


class VectorResources:
    def __init__(self, model=None, client=None):
        self.model = model if model is not None else load_embedding_model()
        if client is None:
            from qdrant_client import QdrantClient

            client = (
                QdrantClient(url=settings.QDRANT_URL)
                if settings.QDRANT_URL
                else QdrantClient(path=settings.QDRANT_PATH)
            )
        self.client = client
        self.model_name = settings.EMBEDDING_MODEL
        self.lock = RLock()

    def ensure_collection(self, collection: str) -> None:
        """Create a cosine collection or verify its existing vector configuration."""
        from qdrant_client.models import Distance, VectorParams

        dimension = embedding_dimension(self.model)
        if dimension is None:
            raise RuntimeError("Embedding model did not report its dimension")
        with self.lock:
            if not self.client.collection_exists(collection):
                self.client.create_collection(
                    collection_name=collection,
                    vectors_config=VectorParams(size=dimension, distance=Distance.COSINE),
                )
            config = self.client.get_collection(collection).config.params.vectors
            if not isinstance(config, VectorParams) or (
                config.size != dimension or config.distance != Distance.COSINE
            ):
                raise RuntimeError(f"Vector collection {collection} does not match the embedding model.")


_resources = None
_resource_lock = RLock()


def get_vector_resources() -> VectorResources:
    global _resources
    with _resource_lock:
        if _resources is None:
            _resources = VectorResources()
        return _resources


def close_vector_resources() -> None:
    """Close the shared client without loading a model if it was never used."""
    global _resources
    with _resource_lock:
        if _resources is not None:
            resources = _resources
            try:
                with resources.lock:
                    resources.client.close()
            finally:
                _resources = None
