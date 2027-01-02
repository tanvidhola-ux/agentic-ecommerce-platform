"""Own conversations in SQL, persist their visible history in LangGraph."""
from uuid import uuid4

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
            raise HTTPException(404, "Conversation not found.")
        return conversation

    async def history(self, conversation, graph):
        snapshot = await graph.aget_state(AgentService.config(conversation.id))
        if "history" in snapshot.values:
            return snapshot.values["history"]
        # An old conversation is migrated on its first new turn.
        # Leave the original rows intact until the upgrade is verified.
        legacy = await self.repository.legacy_history(conversation.id)
        if len(legacy) < conversation.turn_count * 2:
            raise HTTPException(503, "Conversation checkpoint is missing; restore the AI database backup.")
        return legacy

    async def chat(self, user_id: int, conversation_id: str | None, question: str,
                   agent: AgentService) -> ConversationAgentResponse:
        new_conversation = conversation_id is None
        conversation = (await self.repository.create(user_id) if new_conversation
                        else await self.require_owned(user_id, conversation_id))
        thread_id = conversation.id
        run_id = str(uuid4())
        if not await self.repository.claim_run(conversation, run_id):
            raise HTTPException(409, "Conversation is busy or awaiting approval.")

        try:
            transcript = await self.history(conversation, agent.graph)
            window_size = self.history_turns * 2
            history = [{"role": m["role"], "content": m["content"]}
                       for m in transcript[-window_size:]] if window_size else []
            response = await agent.chat(question, history=history, thread_id=thread_id,
                                        transcript=transcript)
        except Exception:
            # No cart/order mutation can execute during a normal chat.
            # A memory tool may already have saved a preference. Do not replay it.
            await self.repository.session.rollback()
            if new_conversation:
                await agent.delete_checkpoint(thread_id)
                conversation = await self.require_owned(user_id, thread_id)
                await self.repository.delete(conversation)
            else:
                await self.repository.release_run(thread_id, run_id)
            await self.repository.session.commit()
            raise

        # The graph's finish node has already saved the completed visible turn.
        # If the following metadata write fails, leave the claim in place rather
        # than silently allowing another writer to overwrite this thread.
        if response.outcome == "awaiting_approval":
            if not await self.repository.create_pending(
                conversation, question, thread_id, response.approval["approval_id"], run_id,
            ):
                raise HTTPException(409, "Conversation changed; inspect pending action.")
        else:
            if not await self.repository.release_run(thread_id, run_id, completed=True):
                raise HTTPException(409, "Conversation changed; inspect conversation history.")
            await self.repository.session.commit()
        return ConversationAgentResponse(**response.model_dump(), conversation_id=thread_id)

    async def resume(self, user_id, conversation_id, request, agent):
        conversation = await self.require_owned(user_id, conversation_id)
        pending = await self.repository.pending(conversation_id)
        if not pending or pending.approval_id != request.approval_id:
            raise HTTPException(404, "Approval not found.")
        if pending.status != "pending" or (request.approve and conversation.turn_count != pending.expected_turn):
            raise HTTPException(409, "Approval already used or conversation changed; check your cart or orders.")
        if pending.thread_id != conversation_id:
            raise HTTPException(409, "Legacy approval must be resolved before upgrade.")
        snapshot = await agent.graph.aget_state(agent.config(conversation_id))
        proposal = snapshot.interrupts[0].value if len(snapshot.interrupts) == 1 else None
        if not proposal or proposal["approval_id"] != pending.approval_id or "tool_call_id" not in proposal:
            raise HTTPException(409, "Approval checkpoint unavailable.")
        if not await self.repository.claim(pending, check_turn=request.approve):
            raise HTTPException(409, "Approval already used or conversation changed.")
        # Fail closed after the one-use SQL claim if execution becomes uncertain.
        response = await agent.resume(conversation_id, request.approve, proposal)
        if response.outcome == "awaiting_approval":
            if not await self.repository.replace_pending(conversation_id, request.approval_id,
                                                        response.approval["approval_id"]):
                raise HTTPException(409, "Approval changed; inspect pending action.")
            return ConversationAgentResponse(**response.model_dump(), conversation_id=conversation_id)
        if not await self.repository.complete_approval(conversation):
            raise HTTPException(409, "Conversation changed; check your cart or orders.")
        await self.repository.remove_pending(conversation_id)
        await self.repository.session.commit()
        return ConversationAgentResponse(**response.model_dump(), conversation_id=conversation_id)

    async def get_approval(self, user_id, conversation_id, graph):
        await self.require_owned(user_id, conversation_id)
        pending = await self.repository.pending(conversation_id)
        if pending is None:
            raise HTTPException(404, "Approval not found.")
        snapshot = await graph.aget_state(AgentService.config(pending.thread_id))
        return {"status": pending.status, "approval": snapshot.interrupts[0].value if len(snapshot.interrupts) == 1 else None}

    async def list_conversations(self, user_id: int, limit: int):
        return await self.repository.list_owned(user_id, limit)

    async def messages(self, user_id: int, conversation_id: str, limit: int, before_id: int | None, graph):
        conversation = await self.require_owned(user_id, conversation_id)
        history = await self.history(conversation, graph)
        if before_id is not None:
            history = [message for message in history if message["id"] < before_id]
        return history[-limit:]

    async def delete(self, user_id: int, conversation_id: str, graph):
        conversation = await self.require_owned(user_id, conversation_id)
        pending = await self.repository.pending(conversation_id)
        if pending:
            if pending.status != "pending" or not await self.repository.claim(pending):
                raise HTTPException(409, "Approval is processing or uncertain; check your cart/orders.")
            await self.repository.remove_pending(conversation_id)
        elif not await self.repository.claim_run(conversation, str(uuid4())):
            raise HTTPException(409, "Conversation is busy.")

        # Erase the whole thread, including old state snapshots.
        if graph.checkpointer is not None:
            await graph.checkpointer.adelete_thread(conversation_id)
        await self.repository.delete(conversation)
        await self.repository.session.commit()
