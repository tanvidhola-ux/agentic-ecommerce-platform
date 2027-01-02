"""Conversation API contracts. The user ID always comes from authentication."""
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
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


class ApprovalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    approval_id: str = Field(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
    approve: bool
