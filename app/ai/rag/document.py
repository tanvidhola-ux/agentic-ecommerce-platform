"""Grounded policy answers with explicit retrieval strategy selection."""
import json
import logging

from app.ai.llm.client import OllamaClient
from app.ai.llm.prompts import DOCUMENT_RAG_PROMPT
from app.ai.retrieval.documents.pipeline import build_document_retrieval
from app.ai.schemas import DocumentRAGResponse, DocumentSource

logger = logging.getLogger(__name__)


class DocumentRAGService:
    def __init__(self, llm=None, retrieval=None):
        self.llm = llm if llm is not None else OllamaClient()
        self.retrieval = retrieval if retrieval is not None else build_document_retrieval(self.llm)

    async def chat(self, message):
        trace, chunks = await self.retrieve_context(message)
        logger.info("Document retrieval strategy=%s searches=%d", trace.strategy, len(trace.search_queries))

        sources = [
            DocumentSource(
                citation_id=f"S{i}",
                source=chunk["source"],
                section=chunk["section"],
                text=chunk["text"],
                score=chunk["score"],
                reranker_score=chunk.get("reranker_score"),
                rrf_score=chunk.get("rrf_score"),
                retrieval_query=chunk.get("retrieval_query"),
            )
            for i, chunk in enumerate(chunks, start=1)
        ]

        if not sources:
            return DocumentRAGResponse(
                answer="I do not have sufficient information.",
                sources=[],
                retrieval=trace,
            )

        context = [
            source.model_dump(exclude={"score", "reranker_score", "rrf_score", "retrieval_query"})
            for source in sources
        ]

        messages = [
            {
                "role": "system",
                "content": DOCUMENT_RAG_PROMPT,
            },
            {
                "role": "user",
                "content": json.dumps(
                    {"question": message, "context": context}, ensure_ascii=False
                ),
            },
        ]
        answer = await self.llm.chat(messages)
        return DocumentRAGResponse(answer=answer, sources=sources, retrieval=trace)

    async def retrieve_context(self, message):
        return await self.retrieval.retrieve(message)
