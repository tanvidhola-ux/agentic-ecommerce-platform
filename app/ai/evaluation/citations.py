"""Deterministic citation format/membership guard (not semantic verification)."""
import re

INSUFFICIENT_INFORMATION = "I do not have sufficient information."
# Find citation-like starts (including unclosed groups), then validate syntax.
CITATION_START = re.compile(r"\[\s*[sS](?=\s*(?:\d|\]|,))")
VALID_GROUP = re.compile(r"\[S[1-9]\d*(?:\s*,\s*S[1-9]\d*)*\]")
CITATION_ID = re.compile(r"S[1-9]\d*")


def citation_ids(answer: str) -> set[str]:
    """Return IDs from syntactically valid citation groups."""
    return {cid for group in VALID_GROUP.findall(answer) for cid in CITATION_ID.findall(group)}


def citation_error(answer: str, allowed_ids: set[str]) -> str | None:
    answer = answer.strip()
    if answer == INSUFFICIENT_INFORMATION:
        return None
    if any(not VALID_GROUP.match(answer, match.start()) for match in CITATION_START.finditer(answer)):
        return "Use valid citation groups, for example [S1] or [S1, S2]."
    ids = citation_ids(answer)
    if not ids:
        return "Cite supplied sources for factual answers, or abstain if none supports the answer."
    if not ids.issubset(allowed_ids):
        return "Only cite IDs that exist in the supplied evidence."
    return None
