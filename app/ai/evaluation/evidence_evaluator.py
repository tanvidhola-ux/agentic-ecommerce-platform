"""Assess whether retrieved excerpts cover the original information needs."""
import json

from app.ai.evaluation.schemas import EvidenceAssessment
from app.ai.llm.prompts import DOCUMENT_EVIDENCE_PROMPT


class EvidenceEvaluator:
    def __init__(self, llm):
        self.llm = llm

    async def evaluate(self, question: str, context: list[dict]) -> EvidenceAssessment:
        reply = await self.llm.chat(
            [
                {"role": "system", "content": DOCUMENT_EVIDENCE_PROMPT},
                {"role": "user", "content": json.dumps(
                    {"question": question, "context": context}, ensure_ascii=False
                )},
            ],
            schema=EvidenceAssessment.model_json_schema(),
        )
        return EvidenceAssessment.model_validate_json(reply)
