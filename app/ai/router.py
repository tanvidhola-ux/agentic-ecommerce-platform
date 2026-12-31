"""Read-only retrieval and standalone (not yet RAG-grounded) chat."""
import logging
import httpx
from fastapi import APIRouter, Depends, HTTPException
from app.ai.schemas import AgentResponse, ChatRequest
from app.ai.agent.service import AgentService
from app.ai.agent.tools.catalog import build_catalog_registry
from app.ai.agent.tools.policies import build_policy_tool
from app.ai.llm.client import OllamaClient
from app.core.dependencies import get_current_user
from app.auth.entities import UserEntity
from app.ai.rag.product import ProductRAGService
from app.ai.schemas import RAGResponse
from app.catalog.service import CatalogService
from app.core.dependencies import get_catalog_service
from app.ai.rag.document import DocumentRAGService
from app.ai.schemas import DocumentRAGResponse

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/ai", tags=["AI Shopping Assistant"])


@router.post("/chat")
async def ai_chat(
    req: ChatRequest,
    user: UserEntity = Depends(get_current_user),
):
    # Standalone chat is intentionally not grounded in the catalog.
    try:
        reply = await OllamaClient().chat([
            {"role": "system", "content": (
                "You are a shopping assistant. You do not have live catalog access "
                "in this chat. Do not invent catalog products, prices or stock."
            )},
            {"role": "user", "content": req.message},
        ])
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
        return await ProductRAGService(catalog).chat(req.message)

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

@router.post("/agent", response_model=AgentResponse)
async def agent_chat(
    req: ChatRequest,
    user: UserEntity = Depends(get_current_user),
    catalog: CatalogService = Depends(get_catalog_service),
):
    try:
        registry = build_catalog_registry(catalog)
        agent = AgentService(registry)
        registry.register(build_policy_tool(agent.llm))
        return await agent.chat(req.message)
    except Exception:
        logger.exception("Agent request failed")
        raise HTTPException(status_code=503, detail="Agent service unavailable.")
