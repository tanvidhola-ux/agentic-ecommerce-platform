"""A single source for a tool's API schema and executable handler."""
from dataclasses import dataclass
from typing import Awaitable, Callable

from pydantic import BaseModel


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    arguments: type[BaseModel]
    handler: Callable[..., Awaitable[dict]]

    def schema(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.arguments.model_json_schema(),
            },
        }
