"""Shared, lazily cached cross-encoder."""
from threading import RLock

from app.core.config import settings


_model = None
_model_lock = RLock()


def get_reranker_model():
    global _model
    with _model_lock:
        if _model is None:
            from sentence_transformers import CrossEncoder

            _model = CrossEncoder(settings.RERANKER_MODEL)
        return _model


def rerank_documents(query, chunks, limit=3):

    if not chunks:
        return []

    model = get_reranker_model()

    pairs = [
        (
            query,
            chunk["section"] + "\n" + chunk["text"]
        )
        for chunk in chunks
    ]

    scores = model.predict(
        pairs,
        batch_size=8
    )

    ranked = sorted(
        zip(chunks, scores),
        key=lambda item: float(item[1]),
        reverse=True
    )

    return [
        {
            **chunk,
            "reranker_score": float(score)
        }
        for chunk, score in ranked[:limit]
    ]
