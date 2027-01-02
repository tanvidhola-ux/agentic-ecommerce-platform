"""Exercise the same LangChain/Ollama adapter used by the API."""
import asyncio
from app.ai.llm.client import OllamaClient


async def main():
    print(await OllamaClient().chat([
        {"role": "system", "content": "You are a helpful shopping assistant."},
        {"role": "user", "content": "I want something to keep coffee hot."},
    ]))


if __name__ == "__main__":
    asyncio.run(main())
