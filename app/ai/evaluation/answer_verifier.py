"""Judge an answer against the actual excerpts, not hypothetical text."""
import json

from app.ai.evaluation.schemas import AnswerAssessment
from app.ai.llm.prompts import DOCUMENT_ANSWER_VERIFIER_PROMPT
from app.ai.llm.structured import structured_chat


class AnswerVerifier:
    def __init__(self, llm):
        self.llm = llm

    async def verify(self, question: str, context: list[dict], answer: str) -> AnswerAssessment:
        return await structured_chat(
            self.llm, DOCUMENT_ANSWER_VERIFIER_PROMPT,
            json.dumps({"question": question, "context": context, "answer": answer}, ensure_ascii=False),
            AnswerAssessment,
        )
