"""Make long-term memory available through the native LangChain tools."""
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from langchain.tools import tool, ToolRuntime
from app.ai.agent.context import runtime_schema
from app.ai.memory.semantic_store import SemanticMemoryStore


MemoryKey = Annotated[str, StringConstraints(
    pattern=r"^preferred_[a-z0-9]+(?:_[a-z0-9]+)+$", max_length=80
)]


class ForgetMemoryArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    key: MemoryKey = Field(description="Stable preference key, e.g. preferred_laptop_brand.")


class SaveMemoryArguments(ForgetMemoryArguments):
    value: str = Field(
        min_length=1, max_length=200,
        description="Explicitly stated, durable shopping preference; not a temporary filter or sensitive data.",
    )


class SearchMemoryArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    query: str = Field(min_length=1, max_length=500, description="Relevant shopping preference to recall.")
    limit: int = Field(default=3, ge=1, le=5)


@tool(args_schema=runtime_schema(SearchMemoryArguments))
async def search_memory(query: str, runtime: ToolRuntime, limit: int = 3) -> dict:
    """Recall the current customer's saved shopping preferences by meaning, only when relevant."""
    records = await SemanticMemoryStore(runtime.store).search(runtime.context.user_id, query, limit)
    return {"memories": records}


@tool(args_schema=runtime_schema(SaveMemoryArguments))
async def save_memory(key: str, value: str, runtime: ToolRuntime) -> dict:
    """Save or replace an explicitly stated lasting shopping preference. Reuse keys; never save sensitive or inferred data."""
    return await SemanticMemoryStore(runtime.store).save(runtime.context.user_id, key, value)


@tool(args_schema=runtime_schema(ForgetMemoryArguments))
async def forget_memory(key: str, runtime: ToolRuntime) -> dict:
    """Delete a saved preference when explicitly requested. Use its known key or search_memory first."""
    return await SemanticMemoryStore(runtime.store).forget(runtime.context.user_id, key)
