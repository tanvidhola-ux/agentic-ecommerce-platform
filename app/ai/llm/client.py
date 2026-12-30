"""Ollama adapter used by query understanding and answer generation."""
import httpx

from app.core.config import settings


class OllamaClient:
    async def chat(self, messages, schema=None):
        payload = {
            "model": settings.OLLAMA_MODEL,
            "messages": messages,
            "stream": False,
            "keep_alive": "30m",
            "options": {"temperature": 0},
        }
        if schema is not None:
            payload["format"] = schema

        async with httpx.AsyncClient(
    timeout=httpx.Timeout(300.0, connect=10.0)
) as client:
            response = await client.post(
                settings.OLLAMA_URL.rstrip("/") + "/api/chat", json=payload
            )
            response.raise_for_status()

        content = response.json()["message"]["content"]
        if not isinstance(content, str):
            raise ValueError("Invalid model response")
        return content
