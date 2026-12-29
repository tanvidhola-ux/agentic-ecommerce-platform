"""Read-only retrieval and standalone (not yet RAG-grounded) chat."""
import logging
import httpx
from fastapi import APIRouter, Depends, HTTPException
from app.ai.schemas import ChatRequest
from app.core.config import settings
from app.core.dependencies import get_current_user
from app.auth.entities import UserEntity
from app.ai.rag_service import RAGService
from app.ai.schemas import RAGResponse
from app.catalog.service import CatalogService
from app.core.dependencies import get_catalog_service
from app.ai.document_rag_service import DocumentRAGService
from app.ai.schemas import DocumentRAGResponse

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/ai", tags=["AI Shopping Assistant"])


@router.post("/chat")
async def ai_chat(
    req: ChatRequest,
    user: UserEntity = Depends(get_current_user),
):
    # Chat remains a separate LLM experiment until RAG is implemented.
    try:
        async with httpx.AsyncClient() as client:
            res = await client.post(
                settings.OLLAMA_URL.rstrip("/") + "/api/chat",
                json={
                    "model": settings.OLLAMA_MODEL,
                    "messages": [
                        {"role": "system", "content": (
                            "You are a shopping assistant. You do not have live catalog access "
                            "in this chat. Do not invent catalog products, prices or stock."
                        )},
                        {"role": "user", "content": req.message},
                    ],
                    "stream": False,
                },
                timeout=60.0,
            )
            res.raise_for_status()
            reply = res.json()["message"]["content"]
            if not isinstance(reply, str):
                raise ValueError("Invalid model response")
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        logger.exception("Local chat model unavailable")
        raise HTTPException(status_code=503, detail="Chat model is unavailable.")
    return {"reply": reply}

@router.post("/rag", response_model=RAGResponse)
async def rag_chat(
    req: ChatRequest,
    user: UserEntity = Depends(get_current_user),
    catalog: CatalogService = Depends(get_catalog_service)
):

    try:
        return await RAGService(catalog).chat(req.message)

    except Exception:
        logger.exception("RAG request failed")

        raise HTTPException(
            status_code=503,
            detail="RAG service unavailable"
        )

@router.post(
    "/document-rag",
    response_model=DocumentRAGResponse
)
async def document_rag_chat(
    req: ChatRequest,
    user: UserEntity = Depends(get_current_user)
):

    try:
        return await DocumentRAGService().chat(
            req.message
        )

    except Exception:

        logger.exception("Document RAG failed")

        raise HTTPException(
            status_code=503,
            detail="Document RAG service unavailable"
        )