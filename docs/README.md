# Developer guide: Agentic E-commerce Platform

This is a code-oriented guide to the modular FastAPI backend and its read-only advanced RAG system. Follow the chapters in order to rebuild the application or trace an existing request. Every diagram describes the implementation at the simplified retrieval-factory milestone, not a planned production architecture.

## Reading map

| Chapter | What you will understand |
| --- | --- |
| [01. Setup and reconstruction](01-setup.md) | Dependencies, migrations, data, configuration, how to build the project in stages |
| [02. System architecture](02-architecture.md) | Module boundaries, dependency injection, objects and request lifetimes, technology choices |
| [03. Database](03-database.md) | ER diagram, tables, SQL vs vectors, transactions and idempotency |
| [04. Authentication](backend/04-auth.md) | Registration, login, tokens, addresses, permissions |
| [05. Catalog](backend/05-catalog.md) | CRUD, filters, products, events |
| [06. Cart and orders](backend/06-orders.md) | Cart, checkout, concurrency, cancellation, state machine |
| [07. Discounts and payments](backend/07-discounts-payments.md) | Strategy, registry, factory, calculations, mock gateways |
| [08. Events and notifications](backend/08-events-notifications.md) | Observer, invoice prototype/builder, notifier decorators |
| [09. AI overview and model lifecycle](ai/09-ai-architecture.md) | LLM vs embeddings vs cross-encoder, lazy loading, structured outputs |
| [10. Indexing and ingestion](ai/10-indexing.md) | Product and document embeddings, hashing, stable IDs, synchronization |
| [11. Product search](ai/11-product-search.md) | SQL filtering, dense search, BM25, RRF, cross-encoder |
| [12. Product RAG](ai/12-product-rag.md) | Query understanding, hard constraints, grounded generation |
| [13. Document retrieval](ai/13-document-retrieval.md) | Strategy/factory/registry, direct/decomposition/multi-query, fallback and groups |
| [14. Document RAG](ai/14-document-rag.md) | Augmentation, citations, generation, trace, limitations |
| [15. API reference](15-api-reference.md) | Every current HTTP endpoint, authentication, example requests |
| [16. Testing and evaluation](16-testing-evaluation.md) | Tests, metrics, experiments, debugging |
| [17. Design decisions and roadmap](17-design-decisions.md) | Patterns and trade-offs, remaining reliability and agentic work |

## Present scope

- SQL owns account, catalog, inventory, discount and order data.
- Qdrant holds derived product and Markdown policy vectors in separate collections.
- Product and document RAG are **read-only** assistants, not autonomous transaction agents. No agent tool execution loop, conversation memory, or multi-agent orchestration is implemented.
- Document RAG supports direct, decomposition and multi-query retrieval plus bounded adaptive fallback. HyDE has been explored separately; it is not a registered runtime strategy at this milestone.
- Stripe/Razorpay and notifications are local simulations. Do not interpret their success messages as real charges, refunds or delivery receipts.

## How to use this guide

Use GitHub's Mermaid rendering to inspect the diagrams; the source is editable text. Each chapter gives exact relative source paths and method names. Open the linked code alongside the explanation. Run examples from the repository root against a disposable development database. The implementation and OpenAPI schema are authoritative if documentation and code diverge.

When altering a service, update its chapter, corresponding diagrams, configuration/API reference and tests in the same change. Distinguish implemented behavior from proposals and experiments.
