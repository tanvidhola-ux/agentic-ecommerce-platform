"""Validated outputs from runtime judges."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class EvidenceAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    status: Literal["sufficient", "partial", "insufficient"]
    missing_queries: list[Annotated[str, Field(min_length=1, max_length=1000)]] = Field(
        max_length=3
    )

    @model_validator(mode="after")
    def validate_status(self):
        if self.status == "sufficient" and self.missing_queries:
            raise ValueError("Sufficient evidence cannot have missing queries")
        return self


class AnswerAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)

    grounded: bool
    relevant: bool
    complete: bool
    citations_supported: bool
    issues: list[Annotated[str, Field(min_length=1, max_length=500)]] = Field(max_length=5)

    @property
    def passed(self) -> bool:
        return self.grounded and self.relevant and self.complete and self.citations_supported and not self.issues
