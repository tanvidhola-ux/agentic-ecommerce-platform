from app.ai.schemas import ProductSearchRequest
from app.ai.llm.prompts import PRODUCT_QUERY_PROMPT
from app.ai.llm.structured import structured_chat


async def understand_product_query(message, llm) -> ProductSearchRequest:
    return await structured_chat(llm, PRODUCT_QUERY_PROMPT, message, ProductSearchRequest)
