# test_llm.py
import httpx

OLLAMA_URL = "http://localhost:11434/api/chat"

payload = {
    "model": "qwen2.5:7b",
    "messages": [
        {"role": "system", "content": "You are a helpful e-commerce shopping assistant."},
        {"role": "user", "content": "I want something to keep my coffee hot for 8 hours."}
    ],
    "stream": False,
    "options": {
        "temperature": 0.3
    }
}

response = httpx.post(OLLAMA_URL, json=payload, timeout=300.0)
data = response.json()
print("🤖 AI Reply:\n", data["message"]["content"])
