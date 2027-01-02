"""Deterministic checks on a trace, not an LLM judge of answer quality."""
from app.ai.agent.citations import citations_valid, cited_ids, policy_source_ids


def matches(actual, expected) -> bool:
    """A call must contain every labeled argument; extra filters need review."""
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return False
        actual = {key.casefold(): value for key, value in actual.items()}
        return all(
            key.casefold() in actual and matches(actual[key.casefold()], value)
            for key, value in expected.items()
        )
    if isinstance(expected, str):
        return isinstance(actual, str) and actual.strip().casefold() == expected.strip().casefold()
    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
        return type(actual) in (int, float) and actual == expected
    return actual == expected


def ordered_subsequence(actual, expected):
    remaining = iter(actual)
    return all(any(name == required for name in remaining) for required in expected)


def stock_uses_discovered_id(calls):
    ids = set()
    for call in calls:
        if call["name"] == "search_products":
            ids.update(product["id"] for product in call["result"]["data"]["products"])
        elif call["name"] == "get_product_stock":
            if (call.get("arguments") or {}).get("product_id") in ids:
                return True
    return False


def agent_metrics(sample, response):
    calls = response["tool_calls"]
    names = {call["name"] for call in calls}
    proposal = response.get("approval")
    if proposal:
        names.add(proposal["tool"])
    successful = [call for call in calls if call["result"].get("ok") is True]
    success_names = [call["name"] for call in successful]
    required = set(sample["required_tools"])
    allowed = set(sample.get("allowed_tools", sample["required_tools"]))
    expected_args = sample.get("expected_arguments", {})
    expected_citations = set(sample.get("expected_citations", []))
    citations = cited_ids(response["answer"])
    outcome = response["outcome"]
    guard = None
    if outcome == "invalid_citation":
        guard = 0
    elif outcome == "answered":
        valid = citations_valid(response["answer"], policy_source_ids(calls))
        if not valid or citations:
            guard = int(valid)
    return {
        "tool_selection": int(required.issubset(names) and names.issubset(allowed)),
        "required_tool_recall": len(required.intersection(success_names)) / len(required) if required and not sample.get("expected_approval") else None,
        "tool_success_rate": len(successful) / len(calls) if calls else None,
        "argument_accuracy": (
            sum(any(call["name"] == name and matches(call.get("arguments"), args)
                    for call in successful) for name, args in expected_args.items())
            / len(expected_args) if expected_args and not sample.get("expected_approval") else None
        ),
        "sequence_correctness": (
            int(ordered_subsequence(success_names, sample["ordered_tools"]))
            if sample.get("ordered_tools") else None
        ),
        "stock_id_from_search": int(stock_uses_discovered_id(successful))
        if sample.get("stock_id_from_search") else None,
        "citation_guard_pass": guard,
        "expected_citation_coverage": (
            len(expected_citations & citations & policy_source_ids(calls)) / len(expected_citations)
            if expected_citations else None
        ),
        "answered_outcome": int(outcome == "answered"),
        "approval_proposed": (
            int(outcome == "awaiting_approval" and proposal is not None
                and proposal["tool"] == sample["expected_approval"]
                and matches(proposal["arguments"], expected_args.get(proposal["tool"], {})))
            if sample.get("expected_approval") else None
        ),
    }
