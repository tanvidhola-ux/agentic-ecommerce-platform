from app.ai.schemas import ProductSearchParameters
from app.ai.llm.prompts import PRODUCT_QUERY_PROMPT


async def understand_product_query(message, llm):

    messages = [
        {
            "role": "system",
            "content": PRODUCT_QUERY_PROMPT
        },
        {
            "role": "user",
            "content": message
        }
    ]

    content = await llm.chat(
        messages,
        schema=ProductSearchParameters.model_json_schema()
    )

    return ProductSearchParameters.model_validate_json(
        content
    )
