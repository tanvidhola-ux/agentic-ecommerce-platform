"""One way to request and validate a structured LLM response."""
from typing import TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


async def structured_chat(llm, prompt: str, user_content: str, schema: type[T]) -> T:
    content = await llm.chat(
        [
            {"role": "system", "content": prompt},
            {"role": "user", "content": user_content},
        ],
        schema=schema.model_json_schema(),
    )
    return schema.model_validate_json(content)
