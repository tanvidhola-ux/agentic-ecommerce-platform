from fastapi import HTTPException
from pydantic import ValidationError

from app.ai.agent.tools.registry import ToolRegistry


class ToolExecutor:
    def __init__(self, registry: ToolRegistry):
        self.registry = registry

    async def execute(self, name: str, arguments: dict) -> dict:
        tool = self.registry.get(name)
        if tool is None:
            return {"ok": False, "error": "unknown_tool"}

        try:
            validated = tool.arguments.model_validate(
                arguments, strict=True
            )
        except ValidationError as exc:
            return {
                "ok": False,
                "error": "invalid_arguments",
                "details": exc.errors(
                    include_url=False,
                    include_input=False,
                    include_context=False,
                ),
            }

        try:
            data = await tool.handler(**validated.model_dump())
        except HTTPException as exc:
            if exc.status_code == 404:
                return {"ok": False, "error": "not_found"}
            if exc.status_code in (401, 403):
                return {"ok": False, "error": "not_authorized"}
            raise

        return {"ok": True, "data": data}
