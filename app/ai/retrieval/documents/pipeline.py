"""Compose retrieval strategies, select one, and finalize evidence."""
from dataclasses import dataclass
from typing import TypedDict
from langgraph.graph import StateGraph, START, END
from langgraph.runtime import Runtime

from app.ai.retrieval.documents.backend import DocumentSearchBackend
from app.ai.retrieval.documents.base import RetrievalPlan, RetrievalRequest, RetrievalResult
from app.ai.retrieval.documents.factory import RetrievalStrategyFactory
from app.ai.retrieval.documents.selector import RetrievalStrategySelector
from app.ai.schemas import DocumentRetrievalTrace
from app.core.config import settings


class DocumentRetrievalPipeline:
    def __init__(
        self, llm, *, backend=None, selector=None, registry=None
    ):
        self.backend = (
            backend if backend is not None
            else DocumentSearchBackend(
                use_reranker=settings.DOCUMENT_RAG_USE_RERANKER
            )
        )
        self.selector = (
            selector if selector is not None
            else RetrievalStrategySelector(
                llm,
                mode=settings.DOCUMENT_RAG_RETRIEVAL_MODE,
                min_score=settings.DOCUMENT_RAG_MULTI_QUERY_MIN_SCORE,
            )
        )
        self.factory = RetrievalStrategyFactory(self.backend, llm, registry=registry)

    async def retrieve(self, question) -> tuple[DocumentRetrievalTrace, list[dict]]:
        state = await RETRIEVAL_GRAPH.ainvoke({"question": question}, context=RetrievalContext(self))
        return state["result"].trace, state["chunks"]

    async def retrieve_missing(self, question: str, queries: list[str]) -> list[dict]:
        """One targeted corrective batch (at most three distinct queries).

        The caller already has evidence; bypass planning and normal fallback.
        Each missing requirement gets its own group, just like decomposition.
        """
        distinct = []
        seen = set()
        for query in queries:
            query = query.strip()
            if query and query.casefold() not in seen:
                distinct.append(query)
                seen.add(query.casefold())
            if len(distinct) == 3:
                break
        if not distinct:
            return []
        plan = RetrievalPlan("decomposition", tuple(distinct), "missing_evidence")
        strategy = self.factory.create(plan.strategy)
        result = await strategy.retrieve(RetrievalRequest(question, plan))
        return await self.backend.finalize(result.groups)

class RetrievalState(TypedDict):
    question: str
    plan: RetrievalPlan
    result: RetrievalResult
    fallback: RetrievalPlan | None
    chunks: list[dict]


@dataclass
class RetrievalContext:
    pipeline: DocumentRetrievalPipeline


async def select_node(state: RetrievalState, runtime: Runtime[RetrievalContext]):
    return {"plan": await runtime.context.pipeline.selector.select(state["question"])}


async def search_node(state: RetrievalState, runtime: Runtime[RetrievalContext]):
    pipeline = runtime.context.pipeline
    plan = state["plan"]
    result = await pipeline.factory.create(plan.strategy).retrieve(RetrievalRequest(state["question"], plan))
    fallback = pipeline.selector.fallback(state["question"], result) if plan.strategy == "direct" else None
    return {"result": result, "fallback": fallback}


async def fallback_node(state: RetrievalState, runtime: Runtime[RetrievalContext]):
    plan = state["fallback"]
    strategy = runtime.context.pipeline.factory.create(plan.strategy)
    return {"result": await strategy.retrieve(RetrievalRequest(
        state["question"], plan, state["result"].groups[0].candidates,
    ))}


async def finalize_node(state: RetrievalState, runtime: Runtime[RetrievalContext]):
    return {"chunks": await runtime.context.pipeline.backend.finalize(state["result"].groups)}


def build_retrieval_graph():
    builder = StateGraph(RetrievalState, context_schema=RetrievalContext)
    builder.add_node("select", select_node)
    builder.add_node("search", search_node)
    builder.add_node("fallback", fallback_node)
    builder.add_node("finalize", finalize_node)
    builder.add_edge(START, "select")
    builder.add_edge("select", "search")
    builder.add_conditional_edges("search", lambda state: "fallback" if state["fallback"] else "finalize",
                                  {"fallback": "fallback", "finalize": "finalize"})
    builder.add_edge("fallback", "finalize")
    builder.add_edge("finalize", END)
    return builder.compile()


RETRIEVAL_GRAPH = build_retrieval_graph()
