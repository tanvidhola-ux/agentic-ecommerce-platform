"""Manual Ollama smoke test, not an automatically executed pytest test."""
import httpx
from app.core.config import settings


def main():
    response = httpx.post(
        settings.OLLAMA_URL.rstrip("/") + "/api/chat",
        json={
            "model": settings.OLLAMA_MODEL,
            "messages": [
                {"role": "system", "content": "You are a helpful shopping assistant."},
                {"role": "user", "content": "I want something to keep coffee hot."},
            ],
            "stream": False,
            "options": {"temperature": 0.3},
        },
        timeout=300.0,
    )
    response.raise_for_status()
    print(response.json()["message"]["content"])


if __name__ == "__main__":
    main()
