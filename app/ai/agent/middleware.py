"""Only application safeguards; LangChain executes tools and routes the loop."""
from datetime import datetime, timezone
import json
from uuid import uuid4

from fastapi import HTTPException
from langchain.agents.middleware import AgentMiddleware, hook_config
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage, RemoveMessage
from langgraph.graph.message import REMOVE_ALL_MESSAGES

from app.ai.agent.state import AgentState
from app.ai.agent.citations import citations_valid, policy_source_ids
from app.ai.agent.tools.orders import WRITE_SCHEMAS


def traces(messages):
    """Build the public trace from native tool messages for this turn only."""
    calls, results = {}, []
    for message in messages:
        if isinstance(message, HumanMessage):
            calls, results = {}, []
        elif isinstance(message, AIMessage):
            calls.update({call["id"]: call for call in message.tool_calls})
        elif isinstance(message, ToolMessage) and message.tool_call_id in calls:
            call = calls[message.tool_call_id]
            try:
                result = json.loads(message.content)
            except (ValueError, TypeError):
                result = {"ok": False, "error": "tool_failed"}
            results.append({"name": call["name"], "arguments": call["args"], "result": result})
    return results


def tool_result(call, result):
    return ToolMessage(name=call["name"], tool_call_id=call["id"],
                       content=json.dumps(result, ensure_ascii=False))


def validation_error(exc):
    """Native LangChain tool validation callback; do not echo raw input."""
    return json.dumps({"ok": False, "error": "invalid_arguments",
                       "details": exc.errors(include_url=False, include_input=False, include_context=False)})


class ShoppingMiddleware(AgentMiddleware):
    state_schema = AgentState

    async def awrap_model_call(self, request, handler):
        response = await handler(request)
        for message in response.result:
            if isinstance(message, AIMessage):
                if message.invalid_tool_calls or not isinstance(message.content, str):
                    raise ValueError("Invalid model response")
                # Some local models reuse tool call IDs.
                message.tool_calls = [{**call, "id": str(uuid4())} for call in message.tool_calls]
        return response

    @hook_config(can_jump_to=["end"])
    async def aafter_model(self, state, runtime):
        message = state["messages"][-1]
        count = state["iterations"] + 1
        calls = message.tool_calls
        update = {"iterations": count}
        if not calls:
            answer = message.content.strip()
            if not answer:
                raise ValueError("Empty final model response")
            update.update(answer=answer, outcome="answered")
        elif count >= runtime.context.max_iterations:
            update.update(answer="I could not complete the request within the iteration limit.",
                          outcome="iteration_limit", jump_to="end")
        elif len(traces(state["messages"])) + len(calls) > runtime.context.max_tool_calls:
            update.update(answer="I could not complete the request within the tool limit.",
                          outcome="tool_limit", jump_to="end")
        return update

    @hook_config(can_jump_to=["end"])
    async def abefore_model(self, state, runtime):
        # Stop after a rejected or failed write instead of allowing a model retry
        # or a false success claim; a customer can start a fresh turn.
        last = state["messages"][-1]
        if isinstance(last, ToolMessage):
            completed = traces(state["messages"])
            if completed and completed[-1]["name"] in WRITE_SCHEMAS:
                result = completed[-1]["result"]
                error = result.get("error", "")
                if not result.get("ok") and (error in {
                    "customer_rejected", "preview_changed", "approval_required", "approval_mismatch",
                } or error.startswith("action_failed_")):
                    return {"jump_to": "end", "outcome": "answered",
                            "answer": result.get("message", "The action was not completed.")}
        return None

    async def awrap_tool_call(self, request, handler):
        call, runtime = request.tool_call, request.runtime
        batch = next((m.tool_calls for m in reversed(request.state["messages"])
                      if isinstance(m, AIMessage)), [])
        if len(batch) > 1 and any(c["name"] in WRITE_SCHEMAS for c in batch):
            return tool_result(call, {"ok": False, "error": "request_action_alone"})
        if request.tool is None:
            return tool_result(call, {"ok": False, "error": "unknown_tool"})
        # Do not allow a model to supply/override injected runtime information.
        args = call["args"]
        if "runtime" in args:
            return tool_result(call, {"ok": False, "error": "invalid_arguments"})
        # ToolNode may execute independent calls in parallel. Our FastAPI
        # request shares one AsyncSession, which is not concurrency-safe.
        async with runtime.context.lock:
            try:
                message = await handler(request)
            except HTTPException as exc:
                if exc.status_code == 404:
                    return tool_result(call, {"ok": False, "error": "not_found"})
                if exc.status_code in (401, 403):
                    return tool_result(call, {"ok": False, "error": "not_authorized"})
                raise
        if isinstance(message, ToolMessage):
            data = json.loads(message.content)
            result = data if message.status == "error" or call["name"] in WRITE_SCHEMAS else {"ok": True, "data": data}
            return tool_result(call, result)
        return message

    async def aafter_agent(self, state, runtime):
        history = state["history"]
        completed = traces(state["messages"])
        answer, outcome = state["answer"], state["outcome"]
        if not citations_valid(answer, policy_source_ids(completed)):
            answer, outcome = "I could not verify the source references in my answer.", "invalid_citation"
        # Actual successful writes are reported even if the final model omits them.
        confirmations = [t["result"]["message"] for t in completed
                         if t["name"] in WRITE_SCHEMAS and t["result"].get("ok")
                         and t["result"].get("message")]
        if confirmations:
            # Keep follow-up questions and other requested information, but
            # append authoritative confirmations from the business services.
            answer = answer + "\n\nConfirmed actions:\n" + "\n".join(confirmations)
        next_id = history[-1]["id"] + 1 if history else 1
        now = datetime.now(timezone.utc).isoformat()
        return {"answer": answer, "outcome": outcome, "tool_calls": completed,
                "history": [*history,
                    {"id": next_id, "role": "user", "content": state["question"], "created_at": now},
                    {"id": next_id + 1, "role": "assistant", "content": answer, "created_at": now}],
                "messages": [RemoveMessage(id=REMOVE_ALL_MESSAGES)]}
