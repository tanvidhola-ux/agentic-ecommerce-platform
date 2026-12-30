"""Transparent metrics for manually labeled document questions and judged claims."""
from pydantic import BaseModel, ConfigDict, Field


class ClaimJudgment(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    claim: str = Field(min_length=1, max_length=1000)
    supported_by_context: bool
    has_citation: bool
    citation_supports_claim: bool


class GenerationJudgment(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    claims: list[ClaimJudgment] = Field(max_length=30)
    correct: bool
    relevant: bool
    complete: bool
    abstained: bool
    acknowledges_missing: bool


def source_key(source):
    return source["source"], source["section"]


def retrieval_metrics(sources, expected_sources):
    returned = {source_key(s) for s in sources}
    relevant = {source_key(s) for s in expected_sources}
    matched = returned & relevant
    # No gold sources for unanswerable cases: report N/A instead of rewarding
    # or penalizing a retrieval system just for returning top-k candidates.
    if not relevant:
        return {"context_precision": None, "context_recall": None}
    return {
        "context_precision": len(matched) / len(returned) if returned else 0.0,
        "context_recall": len(matched) / len(relevant),
    }


def generation_metrics(judgment: GenerationJudgment, answerability: str):
    claims = judgment.claims
    cited = [claim for claim in claims if claim.has_citation]
    supported_citations = sum(claim.citation_supports_claim for claim in cited)
    return {
        "faithfulness": sum(c.supported_by_context for c in claims) / len(claims) if claims else None,
        "correctness": float(judgment.correct),
        "answer_relevance": float(judgment.relevant),
        "completeness": float(judgment.complete),
        "citation_correctness": supported_citations / len(cited) if cited else None,
        "citation_completeness": supported_citations / len(claims) if claims else None,
        "appropriate_abstention": (
            float(judgment.abstained and not claims) if answerability == "none" else
            float(judgment.acknowledges_missing and not judgment.abstained) if answerability == "partial" else
            float(not judgment.abstained)
        ),
    }
