import httpx
import pytest

from evaluation.agent_metrics import agent_metrics, matches
from evaluation.common import EvaluationSession
from tests.test_agent_citations import policy_trace


def response(answer, calls=(), outcome="answered"):
    return {"answer": answer, "tool_calls": list(calls), "outcome": outcome}


def trace(name, arguments, data=None, ok=True):
    return {"name": name, "arguments": arguments, "result": {
        "ok": ok, "data": data or {},
    }}


def test_greeting_has_no_required_calls_or_citations():
    metrics = agent_metrics({"required_tools": []}, response("Hello!"))
    assert metrics["tool_selection"] == 1
    assert metrics["required_tool_recall"] is None
    assert metrics["tool_success_rate"] is None
    assert metrics["expected_citation_coverage"] is None
    assert metrics["citation_guard_pass"] is None


def test_mixed_case_detects_missing_tool_or_argument():
    sample = {
        "required_tools": ["search_products", "search_policy"],
        "expected_arguments": {"search_products": {"brand": "HP", "max_price": 80000, "attributes": {"RAM": "16GB"}}},
        "expected_citations": ["return_policy.md:2"],
    }
    search = trace("search_products", {"brand": "HP", "max_price": 80000})
    metrics = agent_metrics(sample, response("HP", [search]))
    assert metrics["tool_selection"] == 0
    assert metrics["required_tool_recall"] == .5
    assert metrics["argument_accuracy"] == 0
    assert metrics["expected_citation_coverage"] == 0
    search["arguments"]["attributes"] = {"RAM": "16GB"}
    metrics = agent_metrics(sample, response("HP [return_policy.md:2]", [
        search, policy_trace("return_policy.md:2")
    ]))
    assert metrics["tool_selection"] == 1
    assert metrics["required_tool_recall"] == 1
    assert metrics["argument_accuracy"] == 1
    assert metrics["expected_citation_coverage"] == 1
    assert metrics["citation_guard_pass"] == 1


def test_failed_calls_and_blocked_citations_are_not_successes():
    sample = {"required_tools": ["search_products"], "expected_arguments": {"search_products":{"brand":"HP"}}}
    calls = [trace("search_products", {"brand": "HP"}, ok=False)]
    metrics = agent_metrics(sample, response("Could not verify.", calls, "invalid_citation"))
    assert metrics["tool_selection"] == 1
    assert metrics["required_tool_recall"] == 0
    assert metrics["argument_accuracy"] == 0
    assert metrics["tool_success_rate"] == 0
    assert metrics["citation_guard_pass"] == 0
    assert metrics["answered_outcome"] == 0


def test_optional_tools_and_unexpected_tool_attempts():
    sample = {"required_tools": [], "allowed_tools": ["search_policy"]}
    assert agent_metrics(sample, response("No", [policy_trace("return_policy.md:1")]))["tool_selection"] == 1
    assert agent_metrics(sample, response("No", [trace("delete_product", {}, ok=False)]))["tool_selection"] == 0


def test_sequential_dependency_uses_id_from_earlier_search():
    sample = {"required_tools": ["search_products", "get_product_stock"],
              "ordered_tools": ["search_products", "get_product_stock"], "stock_id_from_search": True}
    search = trace("search_products", {"query": "HP"}, {"products": [{"id": 5}]})
    stock = trace("get_product_stock", {"product_id": 5}, {"stock": 8})
    metrics = agent_metrics(sample, response("8", [search, stock]))
    assert metrics["sequence_correctness"] == metrics["stock_id_from_search"] == 1
    metrics = agent_metrics(sample, response("8", [stock, search]))
    assert metrics["sequence_correctness"] == metrics["stock_id_from_search"] == 0
    stock["arguments"]["product_id"] = 6
    metrics = agent_metrics(sample, response("8", [search, stock]))
    assert metrics["sequence_correctness"] == 1
    assert metrics["stock_id_from_search"] == 0


def test_argument_matching():
    assert matches({"RAM": "16GB", "Storage": "512GB"}, {"ram": "16gb"})
    assert matches(80000.0, 80000)
    assert not matches(True, 1)
    assert not matches("80000", 80000)


@pytest.mark.asyncio
async def test_agent_session_uses_agent_endpoint():
    def handler(request):
        assert request.url.path == "/api/v1/ai/agent"
        assert request.headers["authorization"] == "Bearer test"
        return httpx.Response(200, json={"answer": "ok"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        session = EvaluationSession(client, "http://test", "test", endpoint="/ai/agent")
        result, latency = await session.ask("Hello")
        assert result == {"answer": "ok"}
        assert latency >= 0


@pytest.mark.asyncio
async def test_cli_writes_trace_and_manual_review_without_judge(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace
    from evaluation import evaluate_agent

    sample = {"id": "greeting", "question": "Hello", "required_tools": [],
              "expected_answer": "Greet customer"}
    dataset = tmp_path / "data.json"
    dataset.write_text(json.dumps([sample]), encoding="utf-8")
    output = tmp_path / "report.json"
    args = SimpleNamespace(dataset=dataset, output=output, case="greeting",
                           base_url="http://test", label="mock", http_timeout=10)
    real_client = httpx.AsyncClient

    def handler(request):
        assert request.url.path == "/api/v1/ai/agent"
        return httpx.Response(200, json={
            "answer": "Hello", "iterations": 1, "tool_calls": [], "outcome": "answered"
        })

    monkeypatch.setattr(evaluate_agent.httpx, "AsyncClient", lambda **kwargs: real_client(
        transport=httpx.MockTransport(handler), **kwargs
    ))
    assert await evaluate_agent.evaluate(args, "test-token") == 0
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["total_cases"] == report["completed_endpoint_cases"] == 1
    assert report["summary"]["tool_selection"] == {"mean": 1, "evaluated": 1}
    assert report["cases"][0]["manual_review"] is None
    assert report["cases"][0]["expected_answer"] == "Greet customer"
    assert "test-token" not in output.read_text(encoding="utf-8")
