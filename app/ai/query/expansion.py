from app.ai.schemas import MultiQueryResult
from app.ai.llm.prompts import MULTI_QUERY_PROMPT


async def generate_query_variations(query: str, llm) -> list[str]:
    messages = [
        {
            "role": "system",
            "content": MULTI_QUERY_PROMPT,
        },
        {"role": "user", "content": query},
    ]
    content = await llm.chat(messages, schema=MultiQueryResult.model_json_schema())
    result = MultiQueryResult.model_validate_json(content)
    # Search the original first; ignore empty and case-insensitive duplicates.
    queries = [query]
    seen = {query.strip().casefold()}
    for variation in result.queries:
        variation = variation.strip()
        if variation and variation.casefold() not in seen:
            queries.append(variation)
            seen.add(variation.casefold())
    return queries
