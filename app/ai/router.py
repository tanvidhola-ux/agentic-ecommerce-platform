"""Read-only retrieval and standalone (not yet RAG-grounded) chat."""
import logging
import httpx
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Query, Response, Request
from sqlalchemy.ext.asyncio import AsyncSession
from app.ai.schemas import ChatRequest
from app.ai.memory.repository import ConversationRepository
from app.ai.memory.schemas import (
    ConversationChatRequest, ConversationAgentResponse, ConversationOut, ConversationMessageOut, ApprovalRequest,
)
from app.ai.memory.service import ConversationService
from app.core.database import get_db_session
from app.core.config import settings
from app.ai.agent.service import AgentService
from app.ai.agent.context import AgentContext
from app.ai.agent.tools.orders import OrderTools
from app.orders.service import OrderService
from app.core.dependencies import get_order_service
from app.ai.agent.tools.memory import MemoryKey
from app.ai.memory.semantic_store import SemanticMemoryStore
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

def get_conversation_service(db: AsyncSession = Depends(get_db_session)) -> ConversationService:
    return ConversationService(ConversationRepository(db), settings.AGENT_HISTORY_TURNS)


def authenticated_user_id(user: UserEntity) -> int:
    if user.id is None:
        raise HTTPException(status_code=401, detail="Authenticated user ID required.")
    return user.id


def get_agent_graph(request: Request):
    return request.app.state.agent_graph


def get_agent_service(
    user: UserEntity = Depends(get_current_user),
    catalog: CatalogService = Depends(get_catalog_service),
    orders: OrderService = Depends(get_order_service),
    graph=Depends(get_agent_graph),
):
    context = AgentContext(catalog=catalog, user_id=authenticated_user_id(user),
                           actions=OrderTools(orders, catalog, user))
    return AgentService(context, graph=graph)


@router.post("/agent", response_model=ConversationAgentResponse)
async def agent_chat(
    req: ConversationChatRequest,
    user: UserEntity = Depends(get_current_user),
    agent: AgentService = Depends(get_agent_service),
    conversations: ConversationService = Depends(get_conversation_service),
):
    try:
        return await conversations.chat(
            authenticated_user_id(user), str(req.conversation_id) if req.conversation_id else None,
            req.message, agent,
        )
    except HTTPException:
        raise
    except Exception:
        logger.exception("Agent request failed")
        raise HTTPException(503, "Agent service unavailable.")


@router.post("/conversations/{conversation_id}/approval", response_model=ConversationAgentResponse)
async def approve_action(
    conversation_id: UUID,
    req: ApprovalRequest,
    user: UserEntity = Depends(get_current_user),
    agent: AgentService = Depends(get_agent_service),
    conversations: ConversationService = Depends(get_conversation_service),
):
    try:
        return await conversations.resume(authenticated_user_id(user), str(conversation_id), req, agent)
    except HTTPException:
        raise
    except Exception:
        logger.exception("Approval execution failed")
        raise HTTPException(503, "Action outcome may be uncertain. Check your cart or orders before retrying.")


@router.get("/conversations/{conversation_id}/approval")
async def pending_action(
    conversation_id: UUID,
    user: UserEntity = Depends(get_current_user),
    conversations: ConversationService = Depends(get_conversation_service),
    graph=Depends(get_agent_graph),
):
    return await conversations.get_approval(authenticated_user_id(user), str(conversation_id), graph)


@router.get("/conversations", response_model=list[ConversationOut])
async def list_conversations(
    user: UserEntity = Depends(get_current_user),
    conversations: ConversationService = Depends(get_conversation_service),
    limit: int = Query(default=20, ge=1, le=100),
):
    return await conversations.list_conversations(authenticated_user_id(user), limit)


@router.get("/conversations/{conversation_id}/messages", response_model=list[ConversationMessageOut])
async def conversation_messages(
    conversation_id: UUID,
    user: UserEntity = Depends(get_current_user),
    conversations: ConversationService = Depends(get_conversation_service),
    limit: int = Query(default=20, ge=1, le=100),
    before_id: int | None = Query(default=None, gt=0),
    graph=Depends(get_agent_graph),
):
    return await conversations.messages(
        authenticated_user_id(user), str(conversation_id), limit, before_id, graph,
    )


@router.delete("/conversations/{conversation_id}", status_code=204, response_class=Response)
async def delete_conversation(
    conversation_id: UUID,
    user: UserEntity = Depends(get_current_user),
    conversations: ConversationService = Depends(get_conversation_service),
    graph=Depends(get_agent_graph),
):
    await conversations.delete(authenticated_user_id(user), str(conversation_id), graph)
    return Response(status_code=204)


@router.get("/memories")
async def list_memories(
    user: UserEntity = Depends(get_current_user),
    limit: int = Query(default=100, ge=1, le=100),
    graph=Depends(get_agent_graph),
):
    return await SemanticMemoryStore(graph.store).list_memories(authenticated_user_id(user), limit)


@router.delete("/memories/{key}")
async def forget_saved_memory(
    key: MemoryKey,
    user: UserEntity = Depends(get_current_user),
    graph=Depends(get_agent_graph),
):
    # Direct deletion is available even if the LLM fails to call forget_memory.
    return await SemanticMemoryStore(graph.store).forget(authenticated_user_id(user), key)
