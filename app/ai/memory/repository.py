"""SQL access only; the service controls conversation ownership and the history window."""
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.memory.models import Conversation, ConversationMessage, PendingApproval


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

    async def legacy_history(self, conversation_id: str):
        rows = await self.session.scalars(select(ConversationMessage).where(
            ConversationMessage.conversation_id == conversation_id,
        ).order_by(ConversationMessage.id))
        return [{"id": row.id, "role": row.role, "content": row.content,
                 "created_at": row.created_at.isoformat()} for row in rows]

    async def claim_run(self, conversation, run_id):
        result = await self.session.execute(update(Conversation).where(
            Conversation.id == conversation.id,
            Conversation.user_id == conversation.user_id,
            Conversation.active_run_id.is_(None),
            ~select(PendingApproval.conversation_id).where(
                PendingApproval.conversation_id == conversation.id,
            ).exists(),
        ).values(active_run_id=run_id))
        if result.rowcount != 1:
            await self.session.rollback()
            return False
        await self.session.commit()
        await self.session.refresh(conversation)
        await self.session.commit()
        return True

    async def release_run(self, conversation_id, run_id, *, completed=False):
        values = {"active_run_id": None}
        if completed:
            values.update(turn_count=Conversation.turn_count + 1, updated_at=func.now())
        result = await self.session.execute(update(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.active_run_id == run_id,
        ).values(**values))
        return result.rowcount == 1

    async def complete_approval(self, conversation):
        result = await self.session.execute(update(Conversation).where(
            Conversation.id == conversation.id,
            Conversation.turn_count == conversation.turn_count,
        ).values(turn_count=Conversation.turn_count + 1, updated_at=func.now()))
        return result.rowcount == 1

    async def delete(self, conversation: Conversation) -> None:
        # Explicit child deletion also works in local SQLite installations
        # where foreign-key enforcement is not enabled.
        await self.session.execute(delete(ConversationMessage).where(
            ConversationMessage.conversation_id == conversation.id
        ))
        await self.session.delete(conversation)
        await self.session.flush()

    async def pending(self, conversation_id):
        return await self.session.get(PendingApproval, conversation_id, populate_existing=True)

    async def create_pending(self, conversation, question, thread_id, approval_id, run_id):
        # Serialize pause creation against completed turns and reject stale history.
        guard = await self.session.execute(update(Conversation).where(
            Conversation.id == conversation.id, Conversation.turn_count == conversation.turn_count,
            Conversation.active_run_id == run_id,
        ).values(active_run_id=None))
        if guard.rowcount != 1:
            await self.session.rollback()
            return False
        self.session.add(PendingApproval(
            conversation_id=conversation.id, question=question, thread_id=thread_id,
            approval_id=approval_id, expected_turn=conversation.turn_count, status="pending",
        ))
        await self.session.commit()
        return True

    async def claim(self, pending, *, check_turn=False):
        statement = update(PendingApproval).where(
            PendingApproval.conversation_id == pending.conversation_id,
            PendingApproval.approval_id == pending.approval_id,
            PendingApproval.status == "pending",
        )
        if check_turn:
            statement = statement.where(select(Conversation.id).where(
                Conversation.id == pending.conversation_id,
                Conversation.turn_count == pending.expected_turn,
            ).exists())
        result = await self.session.execute(statement.values(status="claimed"))
        if result.rowcount != 1:
            await self.session.rollback()
            return False
        # Business services commit independently. Persist the one-use claim
        # before execution so a timeout/retry cannot repeat a mutation.
        await self.session.commit()
        return True

    async def replace_pending(self, conversation_id, old_id, new_id):
        result = await self.session.execute(update(PendingApproval).where(
            PendingApproval.conversation_id == conversation_id,
            PendingApproval.approval_id == old_id,
            PendingApproval.status == "claimed",
        ).values(approval_id=new_id, status="pending"))
        if result.rowcount != 1:
            await self.session.rollback()
            return False
        await self.session.commit()
        return True

    async def remove_pending(self, conversation_id):
        await self.session.execute(delete(PendingApproval).where(
            PendingApproval.conversation_id == conversation_id
        ))
        await self.session.flush()
