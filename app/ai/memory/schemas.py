"""Conversation API contracts. The user ID always comes from authentication."""
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from typing import Literal

from app.ai.schemas import AgentResponse, ChatRequest


class ConversationChatRequest(ChatRequest):
    conversation_id: UUID | None = None


class ConversationAgentResponse(AgentResponse):
    conversation_id: UUID


class ConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    created_at: datetime
    updated_at: datetime


class ConversationMessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    role: Literal["user", "assistant"]
    content: str
    created_at: datetime
