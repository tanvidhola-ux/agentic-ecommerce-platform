from app.ai.schemas import MultiQueryResult
from app.ai.llm.prompts import MULTI_QUERY_PROMPT
from app.ai.llm.structured import structured_chat


async def generate_query_variations(query: str, llm) -> list[str]:
    result = await structured_chat(llm, MULTI_QUERY_PROMPT, query, MultiQueryResult)
    # Search the original first; ignore empty and case-insensitive duplicates.
    queries = [query]
    seen = {query.strip().casefold()}
    for variation in result.queries:
        variation = variation.strip()
        if variation and variation.casefold() not in seen:
            queries.append(variation)
            seen.add(variation.casefold())
    return queries
