import json
from dataclasses import dataclass
from typing import TypedDict
from langgraph.graph import StateGraph, START, END
from langgraph.runtime import Runtime

from app.ai.llm.client import OllamaClient
from app.ai.retrieval.products.common import product_context
from app.ai.retrieval.products.factory import get_product_retriever
from app.ai.schemas import RAGResponse, ProductSearchRequest, HybridSearchHit, RerankedSearchHit

from app.ai.query.product_query import understand_product_query
from app.ai.llm.prompts import PRODUCT_RAG_PROMPT
from app.catalog.service import CatalogService


class ProductRAGService:

    def __init__(self, catalog: CatalogService, llm=None):

        self.llm = llm if llm is not None else OllamaClient()

        self.retriever = get_product_retriever(catalog)

    async def understand_query(self, message):
        return await understand_product_query(message, self.llm)

    async def chat(self, message):
        result = await PRODUCT_GRAPH.ainvoke({"message": message}, context=ProductContext(self))
        return RAGResponse(answer=result["answer"], search_parameters=result["parameters"],
                           products=result["products"])

    async def generate_answer(self, message, products):

        context = product_context(products)

        messages = [
            {
                "role": "system",
                "content": PRODUCT_RAG_PROMPT
            },
            {
                "role": "user",
                "content": json.dumps({
                    "question": message,
                    "products": context
                }, ensure_ascii=False)
            }
        ]

        return await self.llm.chat(messages)

class ProductState(TypedDict):
    message: str
    parameters: ProductSearchRequest
    products: list[HybridSearchHit | RerankedSearchHit]
    answer: str


@dataclass
class ProductContext:
    service: ProductRAGService


async def understand_node(state: ProductState, runtime: Runtime[ProductContext]):
    return {"parameters": await runtime.context.service.understand_query(state["message"])}


async def retrieve_node(state: ProductState, runtime: Runtime[ProductContext]):
    return {"products": await runtime.context.service.retriever.search(state["parameters"])}


async def answer_node(state: ProductState, runtime: Runtime[ProductContext]):
    if not state["products"]:
        return {"answer": "No products match your requirements."}
    return {"answer": await runtime.context.service.generate_answer(state["message"], state["products"])}


def build_product_graph():
    builder = StateGraph(ProductState, context_schema=ProductContext)
    builder.add_node("understand", understand_node)
    builder.add_node("retrieve", retrieve_node)
    builder.add_node("answer", answer_node)
    builder.add_edge(START, "understand")
    builder.add_edge("understand", "retrieve")
    builder.add_edge("retrieve", "answer")
    builder.add_edge("answer", END)
    return builder.compile()


PRODUCT_GRAPH = build_product_graph()
