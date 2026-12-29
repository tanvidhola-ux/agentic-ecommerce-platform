from app.ai.schemas import QueryDecompositionResult


async def decompose_query(message, llm):

    messages = [
        {
            "role": "system",
            "content": """
You are an information requirement extraction component
for an e-commerce RAG system.

Identify every independently answerable information
requirement in the customer question.

For each requirement:
- Identify its topic.
- Generate one focused search query.
- Do not combine different policy topics.
- Separate eligibility conditions, exceptions,
  time limits and procedural requirements when
  they need independent evidence.
- Preserve important customer constraints.
- Do not invent requirements.
- Return at most five requirements.
- Do not answer the question.

Example:

User:
Will an order of 900 rupees qualify for free shipping,
how long will delivery take, and can I track my order?

Output:
{
    "requirements": [
        {
            "topic": "Shipping charges",
            "search_query":
                "Does an order of 900 rupees qualify for free shipping?"
        },
        {
            "topic": "Delivery time",
            "search_query":
                "How long does standard delivery take?"
        },
        {
            "topic": "Order tracking",
            "search_query":
                "How can customers track their orders?"
        }
    ]
}

If there is only one information requirement,
return only one item.
Select all applicable policy topics independently.

A single sentence may match multiple policy topics.
Generate a separate search query for each applicable topic.
"""
        },
        {
            "role": "user",
            "content": message
        }
    ]

    content = await llm.chat(
        messages,
        schema=QueryDecompositionResult.model_json_schema()
    )

    result = QueryDecompositionResult.model_validate_json(
        content
    )

    text = message.lower()

    explicit_queries = {}

    if "return" in text and any(
        term in text
        for term in ["day", "week", "window", "period"]
    ):
        explicit_queries["Return Eligibility"] = (
            "What is the return eligibility period?"
        )

    if any(
        term in text
        for term in [
            "packaging",
            "original box",
            "without box",
            "accessories",
            "invoice"
        ]
    ):
        explicit_queries["Packaging Requirements"] = (
            "What packaging and accessories are required for returns?"
        )

    if "refund" in text or "money back" in text:

        explicit_queries["Refund Processing"] = (
            "How long does approved refund processing take?"
        )

    queries = list(explicit_queries.values())

    for item in result.requirements:

        if item.topic not in explicit_queries:
            queries.append(item.search_query.strip())

    queries = list(dict.fromkeys(
        q for q in queries if q
    ))[:5]

    if len(queries) <= 1:
        return [message]

    return queries