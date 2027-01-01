"""SQL access only; the service controls conversation ownership and the history window."""
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.memory.models import Conversation, ConversationMessage


class ConversationRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def create(self, user_id: int) -> Conversation:
        conversation = Conversation(user_id=user_id)
        self.session.add(conversation)
        await self.session.flush()
        return conversation

    async def get_owned(self, user_id: int, conversation_id: str) -> Conversation | None:
        return await self.session.scalar(select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.user_id == user_id,
        ))

    async def list_owned(self, user_id: int, limit: int) -> list[Conversation]:
        rows = await self.session.scalars(select(Conversation).where(
            Conversation.user_id == user_id,
        ).order_by(Conversation.updated_at.desc(), Conversation.id).limit(limit))
        return list(rows)

    async def recent_messages(self, conversation_id: str, limit: int, before_id: int | None = None):
        statement = select(ConversationMessage).where(
            ConversationMessage.conversation_id == conversation_id,
        )
        if before_id is not None:
            statement = statement.where(ConversationMessage.id < before_id)
        rows = await self.session.scalars(statement.order_by(ConversationMessage.id.desc()).limit(limit))
        # Reverse newest-first SQL results so the model sees chronological order.
        return list(reversed(rows.all()))

    async def append_turn(self, conversation: Conversation, question: str, answer: str) -> bool:
        expected_count = conversation.turn_count
        result = await self.session.execute(update(Conversation).where(
            Conversation.id == conversation.id,
            Conversation.user_id == conversation.user_id,
            Conversation.turn_count == expected_count,
        ).values(turn_count=expected_count + 1, updated_at=func.now()))
        if result.rowcount != 1:
            return False

        self.session.add(ConversationMessage(
            conversation_id=conversation.id, role="user", content=question
        ))
        self.session.add(ConversationMessage(
            conversation_id=conversation.id, role="assistant", content=answer
        ))
        await self.session.flush()
        return True

    async def delete(self, conversation: Conversation) -> None:
        # Explicit child deletion also works in local SQLite installations
        # where foreign-key enforcement is not enabled.
        await self.session.execute(delete(ConversationMessage).where(
            ConversationMessage.conversation_id == conversation.id
        ))
        await self.session.delete(conversation)
        await self.session.flush()
