import json

from app.ai.llm.client import OllamaClient
from app.ai.retrieval.products.hybrid import HybridSearchService

from app.ai.schemas import (
    SemanticSearchRequest,
    RAGResponse
)

from app.ai.query.product_query import understand_product_query
from app.ai.llm.prompts import PRODUCT_RAG_PROMPT
from app.catalog.service import CatalogService
from app.core.config import settings
from app.ai.retrieval.products.reranked import RerankedSearchService


class ProductRAGService:

    def __init__(self, catalog: CatalogService, llm=None):

        self.llm = llm if llm is not None else OllamaClient()

        if settings.PRODUCT_RAG_USE_RERANKER:
            self.retriever = RerankedSearchService(catalog)
        else:
            self.retriever = HybridSearchService(catalog)

    async def understand_query(self, message):
        return await understand_product_query(message, self.llm)

    async def chat(self, message):

        parameters = await self.understand_query(message)

        request = SemanticSearchRequest(
            query=parameters.q,
            brand=parameters.brand,
            max_price=parameters.max_price,
            attributes=parameters.attributes,
            limit=5
        )

        products = await self.retriever.search(request)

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

        context = [
            p.model_dump(
                mode="json",
                include={
                    "id",
                    "name",
                    "brand",
                    "price",
                    "description",
                    "attributes",
                    "stock"
                }
            )
            for p in products
        ]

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
