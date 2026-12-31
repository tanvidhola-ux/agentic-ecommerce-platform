import json

from app.ai.llm.client import OllamaClient
from app.ai.retrieval.products.common import product_context
from app.ai.retrieval.products.factory import get_product_retriever
from app.ai.schemas import RAGResponse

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

        parameters = await self.understand_query(message)

        products = await self.retriever.search(parameters)

        if not products:

            answer = "No products match your requirements."

        else:

            answer = await self.generate_answer(
                message,
                products
            )

        return RAGResponse(
            answer=answer,
            search_parameters=parameters,
            products=products
        )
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
