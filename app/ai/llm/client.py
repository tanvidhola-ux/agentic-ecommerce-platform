"""Shared LangChain/Ollama adapter for RAG text and agent messages."""
import httpx
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_ollama import ChatOllama
from ollama import ResponseError

from app.core.config import settings


def to_messages(messages):
    """Convert persisted conversation turns or RAG prompts into messages."""
    classes = {"system": SystemMessage, "user": HumanMessage, "assistant": AIMessage}
    return [classes[msg["role"]](content=msg["content"]) for msg in messages]


class OllamaClient:
    def __init__(self, model=None):
        self.model = model or settings.OLLAMA_MODEL

    def _model(self, schema=None):
        return ChatOllama(
            model=self.model, base_url=settings.OLLAMA_URL,
            temperature=0, keep_alive="30m", format=schema,
            client_kwargs={"timeout": httpx.Timeout(settings.OLLAMA_TIMEOUT_SECONDS, connect=10.0)},
        )

    def chat_model(self):
        return self._model()

    async def invoke(self, messages, *, schema=None, tools=None):
        model = self._model(schema)
        if tools:
            model = model.bind_tools(tools)
        try:
            response = await model.ainvoke(messages)
        except (ResponseError, ConnectionError) as exc:
            raise httpx.HTTPError("Ollama request failed") from exc
        if response.invalid_tool_calls or not isinstance(response.content, str):
            raise ValueError("Invalid model response")
        return response

    async def chat(self, messages, schema=None):
        """Keep the existing RAG interface; callers validate structured JSON."""
        return (await self.invoke(to_messages(messages), schema=schema)).content
