"""Request dependencies injected into native tools, never saved in checkpoints."""
from dataclasses import dataclass, field
from asyncio import Lock
from typing import Annotated, Any

from langchain_core.tools import InjectedToolArg
from pydantic import Field, create_model


@dataclass
class AgentContext:
    catalog: Any = None
    llm: Any = None  # Existing policy retrieval planner
    user_id: int | None = None
    actions: Any = None
    max_iterations: int = 5
    max_tool_calls: int = 8
    approved_proposal: dict | None = None
    lock: Lock = field(default_factory=Lock)


def runtime_schema(schema):
    """Reuse the existing argument model; LangChain hides the injected runtime."""
    return create_model(
        schema.__name__ + "WithRuntime", __base__=schema,
        runtime=(Annotated[Any, InjectedToolArg], Field(exclude=True)),
    )
