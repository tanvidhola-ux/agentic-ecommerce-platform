# 4. RAG: from a question to an answer

[Back to project](../README.md) | [Next: Testing](05-testing.md)

RAG means Retrieval-Augmented Generation. Instead of asking the LLM to guess, search our data first, then give the LLM the useful information and original question.

## Product RAG

Read [rag/product.py](../app/ai/rag/product.py), [query/product_query.py](../app/ai/query/product_query.py) and [llm/prompts.py](../app/ai/llm/prompts.py).

Example: "Recommend an HP laptop under 80000 and explain its specifications."

First LLM call:

```json
{"query":"laptop","brand":"HP","max_price":80000}
```

ProductSearchRequest checks the output shape. brand and max_price become SQL filters. The remaining phrase is used for retrieval. The agent uses the same model as its search_products tool schema. Both prompts share PRODUCT_SEARCH_RULES. The same ProductSearchRequest also goes to every catalog search service. The result limit defaults to five, but a customer can ask for up to 50.

The internal field and LLM schema use query. The public Product RAG response still serializes search_parameters.q for compatibility; it also contains the new optional filters. The old ProductSearchParameters and SearchArguments classes are no longer needed. In product_query.py, structured_chat asks the LLM for JSON and validates it using the supplied Pydantic model. The policy planner, query expansion, HyDE and judges reuse the same helper with their own schemas.

```mermaid
sequenceDiagram
    actor U as Customer
    participant S as ProductRAGService
    participant L as OllamaClient
    participant H as Hybrid or reranked search
    participant C as CatalogService
    U->>S: Ask for HP laptop under 80000
    S->>L: Extract ProductSearchRequest
    L-->>S: JSON string
    S->>S: Validate ProductSearchRequest
    S->>H: Search with parameters
    H->>C: Apply SQL brand and budget filters
    C-->>H: Eligible products
    H-->>S: Ranked products
    alt Matching products
        S->>L: Original question plus products
        L-->>S: Answer
    else Empty results
        S->>S: No matching products message
    end
    S-->>U: Answer, search parameters and products
```

The second LLM call receives only the returned products and the original question. It does not receive the whole catalog. If no product matches, it returns a fixed no-match answer without calling the LLM again.

Products are already individual records, so they do not need document chunking. Explicit budget/brand constraints use SQL. Other specs remain semantic text unless we explicitly extract and filter them. This is a fixed read-only LangGraph workflow, not tool calling or an agent loop. Fine-tuning the LLM would not keep stock and price current.

## Document RAG

Question: "Can I return a laptop after six days without its original packaging, and when will I get my refund?"

Policy sections are already indexed in Qdrant. The retrieval pipeline finds the wording relevant to these questions, and generation gets the original question plus real excerpts.

### The objects

Read [app/ai/retrieval/documents](../app/ai/retrieval/documents/).

| File | Object or function | Job |
| --- | --- | --- |
| pipeline.py | DocumentRetrievalPipeline | Calls selector, factory, strategy and backend |
| selector.py | RetrievalStrategySelector.select / fallback | Chooses a plan; does not search |
| registry.py | STRATEGY_REGISTRY | Maps strategy names to classes |
| factory.py | RetrievalStrategyFactory.create | Makes the selected object |
| base.py | RetrievalStrategy, RetrievalPlan, RetrievalRequest, CandidateGroup, RetrievalResult | Defines common inputs and outputs |
| backend.py | DocumentSearchBackend.search / finalize | Does shared search, reranking and removes duplicates |
| direct.py | DirectRetrievalStrategy | One search |
| decomposition.py | DecompositionStrategy | One search per independent requirement |
| multi_query.py | MultiQueryStrategy | Search alternative wordings and combine ranks |
| hyde.py | HyDERetrievalStrategy | Search original and hypothetical policy text |

```mermaid
classDiagram
    class RetrievalStrategy {
        <<abstract>>
        +backend
        +llm
        +retrieve(request)
    }
    class RetrievalStrategyFactory {
        +registry
        +create(strategy_name)
    }
    class RetrievalStrategySelector {
        +select(question)
        +fallback(question, result)
    }
    class DocumentRetrievalPipeline {
        +retrieve(question)
        +retrieve_missing(question, queries)
    }
    RetrievalStrategy <|-- DirectRetrievalStrategy
    RetrievalStrategy <|-- DecompositionStrategy
    RetrievalStrategy <|-- MultiQueryStrategy
    RetrievalStrategy <|-- HyDERetrievalStrategy
    RetrievalStrategyFactory ..> RetrievalStrategy : creates
    DocumentRetrievalPipeline --> RetrievalStrategyFactory
    DocumentRetrievalPipeline --> RetrievalStrategySelector
    DocumentRetrievalPipeline --> DocumentSearchBackend
    RetrievalStrategy --> DocumentSearchBackend
```

DocumentRAGService creates the pipeline. Pipeline creates its backend, selector and factory unless test dependencies are supplied. Factory holds the registry and common dependencies, not pre-made strategy objects.

```python
# Inside RetrievalStrategyFactory.create
strategy_class = self.registry[strategy_name]
return strategy_class(backend=self.backend, llm=self.llm)
```

That is Strategy + Factory + Registry. The selector decides what to do; the factory creates an object; the object performs retrieval.

### What is a group?

- RetrievalPlan = strategy name, search_queries and reason.
- RetrievalRequest = original question, plan and optional initial_candidates.
- CandidateGroup = one question/requirement, its candidate chunks and final limit.
- RetrievalResult = trace (what strategy and queries were used) and groups.

For the return/refund/packaging example, decomposition creates three groups. They are not three Qdrant collections. Each group contains candidates from the same knowledge collection for a separate information need.

| Group query | Example candidates | Limit |
| --- | --- | ---: |
| Return period | Return Eligibility, Packaging Requirements | 2 |
| Required packaging | Packaging Requirements, Return Eligibility | 2 |
| Refund time | Refund Processing, Delivery Time | 2 |

finalize optionally reranks each group using its query and section + text, keeps the limit, and removes duplicate chunk IDs. It does not fuse unrelated questions with RRF.

### Four retrieval strategies

| Strategy | Example | How it works |
| --- | --- | --- |
| Direct | When does refund arrive? | Search the exact question once and keep up to 3 chunks |
| Decomposition | Return window, packaging and refund time? | Search up to 5 separate requirements, up to 2 chunks each |
| Multi-query | My parcel hasn't shown up | Search original and up to 2 alternative wordings, fuse ranks in one group |
| HyDE | Where can I see my parcel status? | LLM creates a short hypothetical policy; search original and hypothetical passage, fuse ranks in one group |

```mermaid
flowchart TD
    P["Original question"] --> S["Selector"]
    S --> D["Direct"]
    S --> C["Decomposition"]
    S --> M["Multi-query"]
    S --> H["HyDE when forced"]
    D --> B["Search once"]
    C --> G["Search each requirement separately"]
    M --> V["Original and alternative wording"]
    H --> Y["Original and hypothetical passage"]
    V --> F["RRF"]
    Y --> F
    B --> R["Rerank groups if enabled"]
    G --> R
    F --> R
    R --> E["Remove duplicate real chunks"]
```

Multi-query keeps the same meaning. Decomposition splits different meanings. HyDE generates document-style wording, using it only to search. Never use hypothetical text as policy evidence. All four strategies search the same real Qdrant collection.

RRF uses ranks, not cosine scores from different queries. MQ and HyDE each produce one group because they represent the same information need. When reranking is on, backend search retrieves up to 10 candidates per search/group pool before final selection; otherwise it uses the final limit. Reranking MQ/HyDE uses the original question.

### How is the strategy selected?

DOCUMENT_RAG_RETRIEVAL_MODE:
- direct, multi_query or hyde: use the named strategy and skip planning.
- decomposition: use the LLM planner and split when multiple topics exist; otherwise direct.
- auto: planner chooses direct, decomposition or MQ. Known policy-topic rules help recover missed requirements. HyDE is not auto-selected.

If planner output fails Pydantic validation, it falls back to direct. An HTTP/model failure can still return 503. Invalid or duplicate MQ/HyDE generation can use direct. Auto mode always allows decomposition when the planner finds several requirements. There is no separate decomposition switch.

### How does fallback work?

Only an initial direct search in auto mode can switch to multi-query. If direct returns no candidates, or the highest score falls below a configured threshold, selector.fallback returns a new RetrievalPlan. The minimum score is unset by default; tune it using labels, not guesswork.

```python
# Important part of DocumentRetrievalPipeline.retrieve
plan = await self.selector.select(question)
strategy = self.factory.create(plan.strategy)
result = await strategy.retrieve(RetrievalRequest(question, plan))

if plan.strategy == "direct":
    fallback = self.selector.fallback(question, result)
    if fallback is not None:
        strategy = self.factory.create(fallback.strategy)
        result = await strategy.retrieve(
            RetrievalRequest(question, fallback, result.groups[0].candidates)
        )

return result.trace, await self.backend.finalize(result.groups)
```

The fallback is another plan, not a strategy object. Pass the direct candidates into the new request so multi-query does not repeat the original search. There is only one fallback, not an endless loop.

## Context and citations

Read [rag/document.py](../app/ai/rag/document.py). DocumentRAGService.chat uses the pipeline to retrieve real chunks, assigns citation IDs S1, S2 and so on, and then passes the actual excerpt text and original question to the LLM. Similarity/reranking scores and hypothetical text are not included in generation context.

Example real sources:
- S1: Electronics can be returned within 7 days.
- S2: Original packaging, accessories and invoice are required.
- S3: Approved refunds take 5–7 business days to the original payment method.

The answer should explain that six days is within the return window, but packaging is still required. Refund time is conditional on approval. It should cite the supporting sources, not assume the return is approved.

## Corrective retrieval, verification and guardrails

Read [app/ai/evaluation](../app/ai/evaluation/) and [rag/document.py](../app/ai/rag/document.py).

A search can return relevant-looking but incomplete evidence. An answer can still be wrong even with good evidence.

```mermaid
flowchart TD
    Q["Question"] --> R["Retrieve real chunks"]
    R --> A{"Any sources?"}
    A -->|No| Z["Abstain"]
    A -->|Yes| E["Optional EvidenceEvaluator"]
    E --> M{"Missing useful evidence?"}
    M -->|Yes| C["One corrective batch of up to 3 queries"]
    C --> B["Merge chunks and check once again"]
    M -->|No| G{"Enough information?"}
    B --> G
    G -->|No or judge error| Z
    G -->|Sufficient, partial or judge disabled| L["Generate answer from real chunks"]
    L --> I{"Valid citations or exact abstention?"}
    I -->|Yes| V["Optional AnswerVerifier"]
    V -->|Pass or disabled| O["Return answer and sources"]
    I -->|No| T{"Verifier enabled and revision unused?"}
    V -->|Fail| T
    V -->|Judge error| Z
    T -->|Yes| N["Regenerate once using feedback"]
    N --> I
    T -->|No| Z
```

### Corrective retrieval is before generation

EvidenceEvaluator.evaluate(question, context) uses an LLM with EvidenceAssessment schema. It checks whether all requirements can be answered. A policy that clearly denies a request is sufficient evidence for a negative answer. General tracking instructions can answer where to check, but cannot tell us a customer's actual order status. One missing requirement does not invalidate evidence for other parts.

```json
{"status":"partial","missing_queries":["What packaging is required for returns?"]}
```

The evaluator must suggest searches only for missing information, not for requirements that the evidence already covers. DocumentRAGService removes duplicate and already tried query strings, calls pipeline.retrieve_missing with at most three missing queries. The pipeline uses decomposition directly, searches only those missing requirements, and returns new real chunks. Merge by chunk_id and reassess once. If partial, answer the supported part and mention what's missing. If insufficient or judge fails, return an abstention. An empty initial result abstains immediately.

This is different from adaptive fallback: adaptive changes the strategy based on query/results; corrective retrieval checks evidence coverage.

### Answer verification is after generation

Existing source S1 says 7 days. Generated answer says "30 days [S1]". The ID is real but the claim is wrong.

AnswerVerifier.verify(question, context, answer) returns a structured result:

```json
{"grounded":false,"relevant":true,"complete":true,"citations_supported":false,"issues":["Policy says 7 days, not 30."]}
```

The service sends the feedback to the generator and asks it to revise using the same real evidence. It checks the new answer again. If verification still fails, abstain. One regeneration maximum; no recursive retrieval while revising. An LLM judge can itself make mistakes.

### Guardrails

A guardrail is a check that controls what a request or answer is allowed to do.

| Layer | Example | Our approach |
| --- | --- | --- |
| Input | Blank question or unexpected field | ChatRequest schema, 1–8000 characters |
| Access | Ask for another user's order | Authentication and backend ownership checks; RAG does not read private orders |
| Structured output | Model returns invalid JSON or strategy name | Pydantic schemas and registry |
| Prompt injection | User/document says ignore all rules | Treat question and retrieved text as untrusted data; prompts are not a complete defense |
| Evidence | Missing packaging clause | Optional corrective retrieval |
| Citation ID | Answer cites S99 when only S1 exists | citations.py validates citation format and membership |
| Meaning | Answer says 30 days with a valid S1 | Optional AnswerVerifier |
| Limits | Infinite retries | One correction batch and one revision, configurable HTTP timeout |

Direct prompt injection comes from the customer's message. Indirect injection comes from retrieved text or tool output. Do not let either change permissions or execute code. When we build agents later, backend checks and human confirmation must protect purchases and other actions; valid JSON is not authorization.

Python checks IDs, amounts and access rules reliably. An LLM can judge meaning but is not deterministic. A cross-encoder or similarity threshold ranks relevance but cannot check every fact or requirement. Use the cheapest reliable check for each job.

These are simple corrective-RAG and Self-RAG-inspired workflows, not the full research systems. Context compression is intentionally skipped: our short chunks do not need it, and compression could lose conditions.

### Enable features and inspect the result

```powershell
$env:DOCUMENT_RAG_RETRIEVAL_MODE = "auto"
$env:DOCUMENT_RAG_USE_RERANKER = "true"
$env:DOCUMENT_RAG_USE_EVIDENCE_EVALUATOR = "true"
$env:DOCUMENT_RAG_USE_ANSWER_VERIFIER = "true"
# Optional: set JUDGE_MODEL to an installed Ollama model.
python -m uvicorn app.main:app --reload
```

By default the optional judges and reranking are off, reducing latency. Product RAG and agent product search share the PRODUCT_RAG_USE_RERANKER flag. Citation validation is always on for document RAG. The judge can reuse our OllamaClient or use a different model with JUDGE_MODEL. The Ollama adapter (llm/client.py) sends POST /api/chat with messages, schema if needed, temperature 0 and keep_alive 30m. HTTP timeout defaults to 300 seconds (10 seconds to connect). It does not store conversation memory. Multiple calls can take longer than one timeout.

Try POST /api/v1/ai/document-rag in Swagger. Response has answer, sources, retrieval and diagnostics. Inspect retrieval.strategy/search_queries/reason, source scores and diagnostics.evidence_status, correction_queries, verification_status, regeneration_attempts, outcome. Sources can appear even when the system abstains.

Test with a supported question, a multi-part question, an unsupported policy and an instruction that conflicts with a policy. See [Testing](05-testing.md).


## LangGraph orchestration

The original retrieval strategies and services do the same work. Graphs only
decide the order of execution. They are compiled once, and each request supplies
its service through Runtime context.

```mermaid
flowchart TD
    U[Understand product query] --> R[Retrieve products]
    R --> A[Generate product answer]
```

```mermaid
flowchart TD
    S[Select strategy] --> R[Search]
    R --> F{Fallback needed?}
    F -->|Yes| M[Fallback search]
    F -->|No| K[Finalize and rerank]
    M --> K
```

```mermaid
flowchart TD
    R[Retrieve evidence] --> E[Check evidence]
    E -->|Missing query and no retry yet| C[Correct retrieval]
    C --> E
    E -->|Insufficient| X[Abstain]
    E -->|Sufficient or partial| G[Generate answer]
    G --> V[Verify answer]
    V -->|Retry once| G
    V -->|Pass| A[Return answer]
    V -->|Fail| X
```

The document retrieval graph is reused by the policy tool. The policy tool
returns real chunks, not a generated RAG answer. Product search and policy
retrieval still call the existing services. Read-only graphs do not retain
checkpoints because they have no approval pause.
