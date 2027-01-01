"""Load and persist recent conversation turns without another LLM call."""
from fastapi import HTTPException

from app.ai.agent.service import AgentService
from app.ai.memory.repository import ConversationRepository
from app.ai.memory.schemas import ConversationAgentResponse


class ConversationService:
    def __init__(self, repository: ConversationRepository, history_turns: int = 5):
        self.repository = repository
        self.history_turns = history_turns

    async def require_owned(self, user_id: int, conversation_id: str):
        conversation = await self.repository.get_owned(user_id, conversation_id)
        if conversation is None:
            # Do not reveal whether another user's conversation exists.
            raise HTTPException(status_code=404, detail="Conversation not found.")
        return conversation

    async def chat(self, user_id: int, conversation_id: str | None, question: str,
                   agent: AgentService) -> ConversationAgentResponse:
        if conversation_id is None:
            conversation = None
            history = []
        else:
            conversation = await self.require_owned(user_id, conversation_id)
            rows = await self.repository.recent_messages(conversation.id, self.history_turns * 2)
            history = [{"role": row.role, "content": row.content} for row in rows]

        # Existing agent execution is unchanged; only prior messages are added.
        response = await agent.chat(question, history=history)

        # Save only final, user-visible messages. Do not replay private tool
        # traces or failed/blocked drafts into later model calls.
        if conversation is None:
            conversation = await self.repository.create(user_id)
        saved = await self.repository.append_turn(conversation, question, response.answer)
        if not saved:
            raise HTTPException(status_code=409, detail="Conversation changed. Please retry.")
        return ConversationAgentResponse(
            **response.model_dump(), conversation_id=conversation.id,
        )

    async def list_conversations(self, user_id: int, limit: int):
        return await self.repository.list_owned(user_id, limit)

    async def messages(self, user_id: int, conversation_id: str, limit: int, before_id: int | None):
        conversation = await self.require_owned(user_id, conversation_id)
        return await self.repository.recent_messages(conversation.id, limit, before_id)

    async def delete(self, user_id: int, conversation_id: str):
        conversation = await self.require_owned(user_id, conversation_id)
        await self.repository.delete(conversation)
