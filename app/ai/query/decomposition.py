"""Plan policy retrieval; the model proposes a strategy, Python enforces it."""
from app.ai.schemas import QueryDecompositionResult, RetrievalStrategy
from app.ai.llm.prompts import DOCUMENT_RETRIEVAL_PLANNER_PROMPT
from app.ai.llm.structured import structured_chat


def _explicit_policy_queries(message: str) -> dict[str, str]:
    """Small domain-specific safeguards, not a general intent classifier."""
    text = message.casefold()
    queries = {}
    if "return" in text and any(
        term in text for term in ("day", "week", "window", "period")
    ):
        queries["Return Eligibility"] = "What is the return eligibility period?"
    if any(term in text for term in ("packaging", "original box", "without box", "accessories", "invoice")):
        queries["Packaging Requirements"] = "What packaging and accessories are required for returns?"
    if "refund" in text or "money back" in text:
        queries["Refund Processing"] = "How long does approved refund processing take?"
    return queries


async def plan_document_query(message: str, llm) -> tuple[RetrievalStrategy, list[str]]:
    """Return one strategy and independent requirements, not generated answers."""
    result = await structured_chat(
        llm, DOCUMENT_RETRIEVAL_PLANNER_PROMPT, message, QueryDecompositionResult
    )

    # The explicit rules override only known matching policy topics.
    explicit = _explicit_policy_queries(message)
    candidates = list(explicit.values())
    candidates.extend(
        item.search_query for item in result.requirements
        if item.topic not in explicit
    )

    queries = []
    seen = set()
    for candidate in candidates:
        candidate = candidate.strip()
        if candidate and candidate.casefold() not in seen:
            queries.append(candidate)
            seen.add(candidate.casefold())
        if len(queries) == 5:
            break

    # Multiple distinct requirements always take priority over a model label.
    if len(queries) > 1:
        return "decomposition", queries
    # A single requirement retains the actual customer wording.
    if result.strategy == "multi_query":
        return "multi_query", [message]
    return "direct", [message]
