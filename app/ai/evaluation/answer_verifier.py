"""Judge an answer against the actual excerpts, not hypothetical text."""
import json

from app.ai.evaluation.schemas import AnswerAssessment
from app.ai.llm.prompts import DOCUMENT_ANSWER_VERIFIER_PROMPT


class AnswerVerifier:
    def __init__(self, llm):
        self.llm = llm

    async def verify(self, question: str, context: list[dict], answer: str) -> AnswerAssessment:
        reply = await self.llm.chat(
            [
                {"role": "system", "content": DOCUMENT_ANSWER_VERIFIER_PROMPT},
                {"role": "user", "content": json.dumps(
                    {"question": question, "context": context, "answer": answer},
                    ensure_ascii=False,
                )},
            ],
            schema=AnswerAssessment.model_json_schema(),
        )
        return AnswerAssessment.model_validate_json(reply)
