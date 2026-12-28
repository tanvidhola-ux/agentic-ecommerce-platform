# app/ai/router.py
from fastapi import APIRouter, Depends
from pydantic import BaseModel
import httpx
from app.core.dependencies import get_current_user
from app.auth.entities import UserEntity

router = APIRouter(prefix="/ai", tags=["AI Shopping Assistant"])

class ChatRequest(BaseModel):
    message: str

@router.post("/chat")
async def ai_chat(
    req: ChatRequest,
    user: UserEntity = Depends(get_current_user),
):
    # Right now calls local Ollama directly; in Phases 10–13 we upgrade this to RAG + LangGraph + MCP!
    async with httpx.AsyncClient() as client:
        res = await client.post(
            "http://localhost:11434/api/chat",
            json={
                "model": "qwen2.5:7b",
                "messages": [
                    {"role": "system", "content": f"You are helping customer {user.email}."},
                    {"role": "user", "content": req.message},
                ],
                "stream": False,
            },
            timeout=60.0,
        )
    return {"reply": res.json()["message"]["content"]}
