# 12. Product RAG: structured catalog recommendations

[Guide index](../README.md)

Product RAG is retrieval-augmented answer generation over structured catalog records. It differs from policy document RAG: each product is already one logical record, so no document chunking is needed. The LLM does not have direct database access or execute arbitrary tools.

## Components

- [router.py](../../app/ai/router.py): authenticated POST /api/v1/ai/rag, injected catalog service.
- [rag/product.py](../../app/ai/rag/product.py): ProductRAGService, understand_query, chat, generate_answer.
- [query/product_query.py](../../app/ai/query/product_query.py): understand_product_query validates schema-shaped generation.
- [schemas.py](../../app/ai/schemas.py): ChatRequest, ProductSearchParameters(q, brand, max_price), SemanticSearchRequest, RAGResponse.
- [llm/prompts.py](../../app/ai/llm/prompts.py): PRODUCT_QUERY_PROMPT and PRODUCT_RAG_PROMPT.
- [retrieval/products/](../../app/ai/retrieval/products/): hybrid or reranked based on PRODUCT_RAG_USE_RERANKER.

```mermaid
flowchart TD
    U[User question] --> L1[LLM query understanding]
    L1 --> Val[Pydantic validated parameters]
    Val --> Req[SemanticSearchRequest]
    Req --> Search[Hybrid or reranked product retrieval]
    Search --> Empty{Any products?}
    Empty -->|No| No[Deterministic no matching products answer]
    Empty -->|Yes| Aug[Original question + selected live product fields]
    Aug --> L2[LLM grounded answer generation]
    L2 --> Out[Answer, parameters, products]
    No --> Out
```

## Object and call sequence

```mermaid
sequenceDiagram
    actor U as User
    participant R as AI router
    participant S as ProductRAGService
    participant Q as understand_product_query
    participant L as OllamaClient
    participant H as Hybrid / Reranked service
    participant C as CatalogService
    U->>R: POST /ai/rag with message and Bearer
    R->>S: construct(catalog); chat(message)
    S->>Q: understand_query(message)
    Q->>L: chat(messages, ProductSearchParameters schema)
    L-->>Q: JSON string
    Q-->>S: validated ProductSearchParameters
    S->>H: search(SemanticSearchRequest limit=5)
    H->>C: list_products with brand/budget
    C-->>H: eligible SQL products
    H-->>S: ranked live product hits
    alt Empty results
        S-->>R: no matching products response
    else Products found
        S->>S: generate_answer; build JSON context
        S->>L: chat(system prompt, original message + products)
        L-->>S: generated answer string
        S-->>R: RAGResponse
    end
    R-->>U: answer, search_parameters, products
```

Example:
```json
{"message":"Recommend an HP laptop under 80000 and explain its specifications."}
```

First LLM call should extract `{"q":"laptop","brand":"HP","max_price":80000}`. Explicit manufacturer and max price become backend filters. Soft preference ("preferably HP") belongs in q. Missing constraints become null. Schema validates types, not whether the extraction matches the question.

SQL filters HP and price <= 80,000 (upper bound inclusive), availability and stock; remaining candidates are ranked. A second LLM call receives original question plus ID/name/brand/price/description/attributes/stock of returned candidates, not all catalog or vector scores. If no products, answer is deterministic and no second call.

## Why not tool calling or fine-tuning?

This is a fixed pipeline; Python invokes a known search function regardless of model output. True tool calling would allow selecting a tool via defined name/arguments and agent execution loop. Fine-tuning changes weights; it cannot keep rapidly changing stock correct without data retrieval. RAG keeps live information in SQL and passes only relevant candidate context. Query rules/regex could cheaply parse some budgets/brands but can miss varied natural wording; LLM improves flexibility at extra latency and requires semantic testing.

## Limits

- Only q, brand and max_price extracted. Other desired attributes are soft semantic text; no hard category, RAM, min_price extraction yet.
- Structured extraction is not a guarantee. Prompt instructions reduce but do not eliminate hallucinations or prompt injection. No automated factual verifier.
- No tool/action, memory or personal order lookup. Read-only result list is stronger evidence than generated prose. A request for a real payment/cart change should go through authenticated backend actions, not this endpoint.
- Standalone /ai/chat is not grounded at all.

See [tests/test_ai_architecture.py](../../tests/test_ai_architecture.py) for injected LLM/optional reranker behavior and [evaluation](../16-testing-evaluation.md).
