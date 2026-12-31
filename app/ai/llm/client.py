"""Ollama adapter used by query understanding and answer generation."""
import httpx

from app.core.config import settings


class OllamaClient:
    def __init__(self, model=None):
        self.model = model or settings.OLLAMA_MODEL

    async def _request(self, messages, schema=None, tools=None):
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "keep_alive": "30m",
            "options": {"temperature": 0},
        }
        if schema is not None:
            payload["format"] = schema

        if tools is not None:
            payload["tools"] = tools

        async with httpx.AsyncClient(
            timeout=httpx.Timeout(settings.OLLAMA_TIMEOUT_SECONDS, connect=10.0)
        ) as client:
            response = await client.post(
                settings.OLLAMA_URL.rstrip("/") + "/api/chat", json=payload
            )
            response.raise_for_status()

        return response.json()["message"]

    async def chat(self, messages, schema=None):
        message = await self._request(messages, schema=schema)
        content = message["content"]
        if not isinstance(content, str):
            raise ValueError("Invalid model response")
        return content

    async def chat_with_tools(self, messages, tools):
        """Return the full native assistant message, including tool calls."""
        message = await self._request(messages, tools=tools)
        if (
            not isinstance(message, dict)
            or message.get("role") != "assistant"
            or not isinstance(message.get("content"), str)
            or not isinstance(message.get("tool_calls", []), list)
        ):
            raise ValueError("Invalid tool-calling response")
        return message
