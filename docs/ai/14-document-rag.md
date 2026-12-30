# 14. Document RAG: retrieval, augmentation, generation

[Guide index](../README.md)

Document RAG answers store policy questions from indexed Markdown. It does not inspect a customer's actual order status. Use [document retrieval](13-document-retrieval.md) to understand how its evidence is chosen, and [indexing](10-indexing.md) for document lifecycle.

## Main call flow and source contracts

[app/ai/rag/document.py](../../app/ai/rag/document.py) contains DocumentRAGService. [router.py](../../app/ai/router.py) exposes authenticated POST /ai/document-rag. [schemas.py](../../app/ai/schemas.py) defines DocumentSource and DocumentRetrievalTrace. [llm/prompts.py](../../app/ai/llm/prompts.py) has DOCUMENT_RAG_PROMPT.

```mermaid
sequenceDiagram
    actor U as Customer
    participant R as AI router
    participant S as DocumentRAGService
    participant P as DocumentRetrievalPipeline
    participant L as OllamaClient
    U->>R: POST /ai/document-rag + Bearer
    R->>S: construct; chat(message)
    S->>P: retrieve(original message)
    P-->>S: (trace, final chunks)
    S->>S: assign S1, S2... sources and scores
    alt No source
        S-->>R: insufficient information (no generation)
    else Sources
        S->>S: remove diagnostic scores from prompt context
        S->>L: chat(system, JSON original question + context)
        L-->>S: answer string
        S-->>R: DocumentRAGResponse(answer,sources,retrieval)
    end
    R-->>U: JSON
```

### Retrieval

`trace, chunks = await self.retrieval.retrieve(message)` finishes selection, retrieval, fallback, optional reranking and dedup before generation. Chunks are real indexed policy excerpts.

### Augmentation

Convert each chunk to DocumentSource using enumerate(chunks,start=1), citation_id=f"S{i}", source, section, text, score, optional reranker_score, rrf_score and retrieval_query. Citation IDs are per-response labels, unlike stable stored chunk IDs. They are assigned after retrieval and may shift with ordering.

Build context by model_dump excluding diagnostic fields score/reranker_score/rrf_score/retrieval_query. JSON user content includes original message as question and context list with citation_id, source, section, text. Decomposition searches separate requirements but final message always preserves entire original question.

### Generation

`answer = await self.llm.chat(messages)` sends system instructions to cite claims, treat excerpts as data not directions, abstain on missing evidence, evaluate each requirement independently. Returns string without automated factual or citation validation.

```mermaid
flowchart LR
    Original[Original question] --> Context[Augmented prompt]
    Evidence[Final actual policy chunks] --> Context
    Prompt[Grounding instructions] --> Context
    Context --> LLM[Qwen]
    LLM --> Answer[Text with citations]
    Evidence --> Sources[Structured sources]
    Trace[Retrieval trace] --> Response[DocumentRAGResponse]
    Answer --> Response
    Sources --> Response
```

## Example

Question: "Can I return a laptop without its original packaging within six days, and how long will my refund take?"

Example retrieved sources (citation order may differ):
- S1, Return Eligibility: Electronics can be returned within 7 days of delivery.
- S2, Packaging Requirements: Returned products must include original packaging, accessories and invoice.
- S3, Refund Processing: approved refunds take 5–7 business days, original payment method.

A grounded answer should distinguish the return window from the separate packaging requirement: within the window does not automatically mean eligible. Refund timing is conditional on approval. Example: "Six days is within the seven-day window [S1], but original packaging is required [S2]. If approved, refunds are processed within 5–7 business days [S3]."

If asked about international shipping and no policy states it, answer that there is insufficient evidence, not a guess.

## Diagnostics and reliability

| Response field | Meaning |
| --- | --- |
| answer | generated prose, or deterministic insufficient-info message |
| sources | cited evidence candidates and retrieval metadata, not necessarily every source actually cited |
| score | cosine similarity from retrieval_query; for fused hit first occurrence's score |
| reranker_score | optional cross-encoder score, not probability |
| rrf_score | optional rank fusion score (not probability) |
| retrieval.strategy | effective strategy from result trace |
| retrieval.search_queries | query strings represented in final result trace, including original when reused |
| retrieval.reason | selection or fallback reason |

Trace is not a durable audit log or exact count of every attempted search/LLM call on faults; e.g. invalid MQ expansion returns a direct trace. Current endpoint catches exceptions and returns 503 with server log; no self-correction beyond retrieval fallback. Context includes prompt instructions but cannot guarantee prompt-injection defense. A nonempty irrelevant top-k can still yield wrong answers. Citation checking and evidence coverage evaluation are pending. No HyDE text may be included as evidence in future work.

Tests use injected fake LLM/backend to verify orchestration; compare answer quality using real labeled questions independently. See [testing](../16-testing-evaluation.md).
