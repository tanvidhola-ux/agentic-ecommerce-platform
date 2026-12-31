"""Generate a hypothetical passage for retrieval only."""
from app.ai.llm.prompts import HYDE_PROMPT
from app.ai.llm.structured import structured_chat
from app.ai.schemas import HypotheticalDocumentResult


async def generate_hypothetical_document(question: str, llm) -> str:
    result = await structured_chat(llm, HYDE_PROMPT, question, HypotheticalDocumentResult)
    return result.hypothetical_document
