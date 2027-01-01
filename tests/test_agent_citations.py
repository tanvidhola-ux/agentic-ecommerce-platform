import pytest
from unittest.mock import AsyncMock

from app.ai.agent.citations import citations_valid, cited_ids, policy_source_ids
from app.ai.agent.service import AgentService
from app.ai.agent.tools.base import Tool
from app.ai.agent.tools.policies import PolicyArguments
from app.ai.agent.tools.registry import ToolRegistry
from tests.test_agent import FakeLLM, assistant, call


def policy_trace(*ids):
    return {"name": "search_policy", "result": {
        "ok": True, "data": {"sources": [{"citation_id": cid} for cid in ids]},
    }}


def test_only_successful_policy_sources_are_allowed():
    calls = [
        policy_trace("return_policy.md:1"),
        {"name": "search_policy", "result": {"ok": False, "error": "invalid_arguments"}},
        {"name": "search_products", "result": policy_trace("fake.md:1")["result"]},
        policy_trace("shipping_policy.md:2"),
    ]
    assert policy_source_ids(calls) == {"return_policy.md:1", "shipping_policy.md:2"}


@pytest.mark.parametrize("answer,valid", [
    ("Hello!", True),
    ("RAM [16GB]", True),
    ("See [return_policy.md:1].", True),
    ("See [return_policy.md:1, shipping_policy.md:2].", True),
    ("See [return_policy.md:2].", False),
    ("See [return_policy.md:1, unknown.md:2].", False),
    ("See [return_policy.md:1, missing].", False),
    ("See [return_policy.md:1", False),
    ("See [S1].", False),
    ("See [1].", False),
    ("See [return_policy.md:1] and [S2].", False),
    ("Returns take 30 days [return_policy.md:1].", True), # Not a semantic judge.
])
def test_citation_validation(answer, valid):
    allowed = {"return_policy.md:1", "shipping_policy.md:2"}
    assert citations_valid(answer, allowed) is valid


def test_cited_ids():
    assert cited_ids("See [return_policy.md:1, shipping_policy.md:2].") == {
        "return_policy.md:1", "shipping_policy.md:2"
    }


@pytest.mark.asyncio
async def test_fabricated_citation_without_tool_is_blocked():
    llm = FakeLLM([assistant(content="Canceled your order [return_policy.md:2].")])
    response = await AgentService(ToolRegistry(), llm=llm).chat("Cancel my order")
    assert response.outcome == "invalid_citation"
    assert response.iterations == 1
    assert len(llm.requests) == 1
    assert "Canceled" not in response.answer


@pytest.mark.asyncio
@pytest.mark.parametrize("cid,outcome", [
    ("return_policy.md:2", "answered"),
    ("return_policy.md:4", "invalid_citation"),
])
async def test_final_answer_checked_against_actual_tool_result(cid, outcome):
    registry = ToolRegistry()
    registry.register(Tool(
        "search_policy", "Retrieve policy", PolicyArguments,
        AsyncMock(return_value={"sources": [
            {"citation_id": "return_policy.md:2", "text": "Packaging required."}
        ]}),
    ))
    llm = FakeLLM([
        assistant(call("search_policy", {"question": "Packaging?"})),
        assistant(content=f"Packaging required [{cid}]."),
    ])
    response = await AgentService(registry, llm=llm).chat("Can I return it?")
    assert response.outcome == outcome
    assert response.iterations == 2
    assert response.tool_calls[0].arguments == {"question": "Packaging?"}
    assert len(llm.requests) == 2
