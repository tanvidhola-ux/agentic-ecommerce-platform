# 17. Design decisions, trade-offs and roadmap

[Guide index](README.md)

## Pattern reference with real locations

| Pattern / concept | Present implementation | Why | Simpler / alternative |
| --- | --- | --- | --- |
| Repository + data mapper | auth/catalog/orders/discounts repository.py, entity mappers | isolate SQL row access | direct ORM in tiny CRUD prototype |
| Dependency injection | core/dependencies.py, FastAPI Depends | substitute repos/services and request-scoped session | explicit manual wiring in script |
| Strategy | discounts/strategies.py, payments/strategies.py, ai/retrieval/documents | algorithms share interface | functions for a fixed tiny set |
| Factory | discount/payment/state factories, document factory | create object without caller knowing concrete class | constructor/direct mapping when no dependency |
| Registry | class-level registries, STRATEGY_REGISTRY dict | extend named choices without branching factory | simple if/else when only two stable choices |
| State | orders/states.py | validate transitions by current state | transition table for simple finite workflow |
| Facade | OrderService.checkout, RAG services | coordinate multistep business flow | direct calls for small/one-step operation |
| Observer | core/events.py and subscribers | separate emitter from indexing/notifications | direct call or durable outbox / broker |
| Prototype / Builder | notifications/invoice.py | clone template, construct text in steps | dataclass constructor / template engine |
| Decorator | notifications/decorators.py | compose notification behavior | list of notifier functions |
| Adapter-like boundary | OllamaClient, mock payment gateways | isolate API/provider differences | use a single concrete provider directly |
| Lazy process cache | vector_store.py, product_index.py, reranker.py | avoid per-query model initialization | startup preload for predictable first-request latency |

The architecture is SOLID-inspired: responsibility separated, extensions use interfaces/registries, dependency injection enables test substitution. It does not perfectly follow every SOLID rule (e.g. services depend on framework DTOs; repository implementations commit and expose concrete behavior). Avoid adding unnecessary factories or wrappers solely to name patterns.

## RAG techniques and current maturity

| Technique | Status | Choose when |
| --- | --- | --- |
| SQL filter | implemented | Exact price, availability, ownership, known fields |
| BM25 | products | Exact rare tokens/model names |
| Dense search | products + docs | Semantic meaning, paraphrases |
| Hybrid + RRF | products | Mix dense and lexical ranking |
| Cross-encoder rerank | products + docs optional | Improve order of candidates already recalled |
| Structure-aware chunking | Markdown policies | Preserve short headings/sections and citations |
| Incremental indexing | product events + document script | Avoid recomputing unchanged content |
| Structured query understanding | product RAG | Extract hard constraints from language |
| Direct | document RAG | Single specific requirement, low search cost |
| Decomposition | document RAG | Multiple independent requirements; preserve coverage |
| Multi-query | document RAG | Single requirement expressed in varied vocabulary |
| Adaptive selection + bounded fallback | document RAG | Choose approach dynamically before retrieval and retry weak/empty direct once |
| HyDE | prior experiment, not registered | Document-style hypothetical text may help query/document wording mismatch; validate before integrating |
| Context compression | not implemented | Large/noisy context; risk losing conditions |
| Evidence correction and generation verification | not implemented | Detect irrelevant, incomplete or unsupported evidence |
| Agent tool loop / memory / multi-agent | not implemented | Multi-step user tasks requiring actions/results |

Advanced RAG describes retrieval/augmentation improvements; adaptive means strategy changes based on question/results. Our adaptive fallback is a simple heuristic, not evidence that the system implements the full named Adaptive-RAG research architecture. Reranking reorders; compression reduces context content or number of tokens. A high similarity score is not proof of relevance; low score not always irrelevant. HyDE text is an artificial search representation, never policy evidence. Corrective retrieval evaluates evidence and chooses correction/abstention; Self-RAG refers to a trained reflection-token approach, not merely asking the same LLM to critique.

## Next learning and implementation order

Complete each concept with an example, compare alternatives and choose based on need. Learn first; then change a small testable component, integrate and measure.

1. HyDE vs query rewrite vs MQ vs decomposition: generate hypothetical text for one requirement, evaluate as a forced optional strategy, test original intent and fallbacks. Register after selecting interface, never introduce generated evidence.
2. Context selection/compression: test rerank + smaller top-k, extractive span selection, then consider LLM summarization if needed. Preserve source IDs and caveats; compare recall, answer quality/tokens and latency.
3. Corrective retrieval: evaluate evidence coverage, retry bounded strategy if insufficient, abstain when no support. Compare cosine threshold, cross-encoder, structured verifier and human labels.
4. RAG evaluation: increase dataset diversity; evaluate retrieval independently from generation, measure citation support, faithfulness, completeness, latency/cost and negative cases.
5. RAG guardrails: untrusted retrieved text, schema validation, tool/data authorization, bounded prompt inputs, output checks, sensitive-data protection.
6. Agentic layer: explicit typed tool contracts around existing deterministic services, controlled loop/stop limits, state, conversational context and memory, confirmation before mutations, idempotency/recovery, tracing, orchestration comparisons. Introduce more than one agent only when responsibilities measurably benefit.

## Production readiness (not implemented claims)

- Replace simulations with real sandbox-tested payment/notification adapters and durable provider references.
- Add inventory reservation / quote consistency, stronger checkout cancellation race and reconciliation, atomic usage rules, durable event outbox.
- Ensure HTTPS, protected signing secrets, revocable sessions and input/output/log privacy, API rate limits, clear errors.
- Optimize SQL query pagination, BM25 corpus/indexing, use separate Qdrant server when deployment needs concurrency; review vector model/index migration and authorized data access.
- Validate AI grounding, prompt-injection resistance, routing accuracy, abstention, latency/cost and model lifecycle against real datasets.
- Add migration/integration tests and a deployment plan, observability and health checks. Do not call prototype production-ready without these.

## Interview review questions

- Why SQL for current stock and Qdrant for semantic ranking? How do IDs reconnect them?
- Why hash semantic content? Who calls upsert on update, and how are stale points repaired?
- Why not directly add BM25 and cosine scores? What does RRF reward? What can't a reranker recover?
- What is the difference between an embedding model, a cross-encoder and an LLM? How do lazy resource caches behave across processes?
- Explain the planner, factory, registry, strategy, backend and pipeline call order using one question.
- Why decomposition has multiple groups, MQ one group; why pass initial_candidates to fallback?
- When can retrieval results be empty, irrelevant or incomplete? How to measure each?
- What is the actual authorization boundary for an order, coupon and product mutation?
- Explain checkout idempotency vs exactly-once payment, and why an external provider isn't rolled back by SQL.
- Why use a modular monolith and when move to queue/service boundaries?

A good interview answer ties the concept to an actual method and explains the trade-off and limitation, rather than claiming every pattern is necessary.
