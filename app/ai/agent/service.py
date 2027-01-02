"""Run the native agent with the existing conversation API."""
from uuid import uuid4

from langgraph.types import Command
from langchain_core.messages import RemoveMessage
from langgraph.graph.message import REMOVE_ALL_MESSAGES

from app.ai.agent.context import AgentContext
from app.ai.agent.graph import build_agent_graph
from app.ai.agent.middleware import traces
from app.ai.agent.prompts import agent_prompt
from app.ai.llm.client import OllamaClient, to_messages
from app.ai.schemas import AgentResponse


class AgentService:
    def __init__(self, context: AgentContext, graph=None):
        self.context = context
        if self.context.llm is None:
            self.context.llm = OllamaClient()
        self.graph = graph if graph is not None else build_agent_graph()

    @staticmethod
    def config(thread_id):
        return {"configurable": {"thread_id": thread_id}, "recursion_limit": 60}

    @staticmethod
    def response(state):
        interrupts = state.get("__interrupt__", ())
        paused = bool(interrupts)
        return AgentResponse(
            answer="Please review and confirm this action." if paused else state["answer"],
            iterations=state["iterations"],
            tool_calls=traces(state["messages"]) if paused else state["tool_calls"],
            outcome="awaiting_approval" if paused else state["outcome"],
            approval=interrupts[0].value if paused else None,
        )

    async def chat(self, question, history=None, *, thread_id=None, transcript=None):
        names = {"search_products", "search_policy", "place_order"}
        if self.graph.store is not None:
            names.update({"search_memory", "save_memory", "forget_memory"})
        messages = to_messages([
            {"role": "system", "content": agent_prompt(names, history)},
            *(history or []), {"role": "user", "content": question},
        ])
        state = await self.graph.ainvoke(
            {"messages": [RemoveMessage(id=REMOVE_ALL_MESSAGES), *messages],
             "history": transcript or [], "question": question, "iterations": 0, "tool_calls": [],
             "answer": "", "outcome": ""},
            self.config(thread_id or str(uuid4())), context=self.context,
        )
        return self.response(state)

    async def resume(self, thread_id, approve, proposal):
        self.context.approved_proposal = proposal
        state = await self.graph.ainvoke(
            Command(resume=approve), self.config(thread_id), context=self.context,
        )
        return self.response(state)

    async def delete_checkpoint(self, thread_id):
        if self.graph.checkpointer is not None:
            await self.graph.checkpointer.adelete_thread(thread_id)
