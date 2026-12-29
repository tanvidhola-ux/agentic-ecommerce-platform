"""Shared document search and final ranking operations."""
from starlette.concurrency import run_in_threadpool

from app.ai.indexing.knowledge_index import search_documents
from app.ai.ranking.reranker import rerank_documents
from app.ai.retrieval.documents.base import CandidateGroup


class DocumentSearchBackend:
    def __init__(self, *, use_reranker=False, searcher=None, reranker=None):
        self.use_reranker = use_reranker
        self.searcher = searcher if searcher is not None else search_documents
        self.reranker = reranker if reranker is not None else rerank_documents

    def candidate_limit(self, final_limit):
        return 10 if self.use_reranker else final_limit

    async def search(self, query, final_limit):
        hits = await run_in_threadpool(
            self.searcher, query, self.candidate_limit(final_limit)
        )
        return [{**hit, "retrieval_query": query} for hit in hits]

    async def finalize(self, groups: list[CandidateGroup]) -> list[dict]:
        """Rerank each requirement independently, then deduplicate by chunk ID."""
        unique_chunks = {}
        for group in groups:
            if self.use_reranker and group.candidates:
                selected = await run_in_threadpool(
                    self.reranker, group.query, group.candidates, group.limit
                )
            else:
                selected = group.candidates[:group.limit]

            for chunk in selected:
                unique_chunks.setdefault(chunk["chunk_id"], chunk)
        return list(unique_chunks.values())
