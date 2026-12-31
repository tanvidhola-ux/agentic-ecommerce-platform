"""Assess whether retrieved excerpts cover the original information needs."""
import json

from app.ai.evaluation.schemas import EvidenceAssessment
from app.ai.llm.prompts import DOCUMENT_EVIDENCE_PROMPT
from app.ai.llm.structured import structured_chat


class EvidenceEvaluator:
    def __init__(self, llm):
        self.llm = llm

    async def evaluate(self, question: str, context: list[dict]) -> EvidenceAssessment:
        return await structured_chat(
            self.llm, DOCUMENT_EVIDENCE_PROMPT,
            json.dumps({"question": question, "context": context}, ensure_ascii=False),
            EvidenceAssessment,
        )
