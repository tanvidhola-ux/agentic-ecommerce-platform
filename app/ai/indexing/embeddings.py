"""Load the configured embedding model only when first needed."""
from app.core.config import settings


def load_embedding_model():
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(settings.EMBEDDING_MODEL)


def embedding_dimension(model):
    if hasattr(model, "get_embedding_dimension"):
        return model.get_embedding_dimension()
    # Support earlier Sentence Transformers releases.
    return model.get_sentence_embedding_dimension()
