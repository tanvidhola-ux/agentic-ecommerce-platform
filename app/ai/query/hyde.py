"""Generate a hypothetical passage for retrieval only."""
from app.ai.llm.prompts import HYDE_PROMPT
from app.ai.schemas import HypotheticalDocumentResult


async def generate_hypothetical_document(question: str, llm) -> str:
    content = await llm.chat(
        [
            {"role": "system", "content": HYDE_PROMPT},
            {"role": "user", "content": question},
        ],
        schema=HypotheticalDocumentResult.model_json_schema(),
    )
    return HypotheticalDocumentResult.model_validate_json(content).hypothetical_document
