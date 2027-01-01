"""Validate the agent's bracketed policy citation IDs, not the claims."""
import re

# Policy IDs are Markdown filenames followed by a section number.
# Also recognize S1-style and numeric citations so invented IDs cannot pass.
BRACKET_GROUP = re.compile(r"\[([^\[\]\n]*)(\]|(?=\[|\n|$))")
CITATION_LIKE = re.compile(r"\.md\b|^\s*(?:S\s*\d+|\d+\s*$)", re.IGNORECASE)


def policy_source_ids(tool_calls: list[dict]) -> set[str]:
    return {
        source["citation_id"]
        for call in tool_calls
        if call["name"] == "search_policy" and call["result"].get("ok") is True
        for source in call["result"]["data"]["sources"]
    }


def _citation_groups(answer: str):
    for match in BRACKET_GROUP.finditer(answer):
        ids = [part.strip() for part in match.group(1).split(",")]
        if any(CITATION_LIKE.search(cid) for cid in ids):
            yield ids, match.group(2) == "]"


def cited_ids(answer: str) -> set[str]:
    """IDs from recognized, closed bracket groups."""
    return {cid for ids, closed in _citation_groups(answer) if closed for cid in ids}


def citations_valid(answer: str, allowed_ids: set[str]) -> bool:
    # No citation is fine for greetings, product answers and abstentions.
    # It does NOT prove a policy answer is fully cited.
    return all(
        closed and set(ids).issubset(allowed_ids)
        for ids, closed in _citation_groups(answer)
    )
