# 🛒 Agentic E-Commerce Platform Backend

**[Developer documentation](docs/README.md)** — setup, module/class architecture, sequence diagrams, database relationships, API reference, RAG and evaluation.

An asynchronous development prototype of a **Modular Monolith** built with **FastAPI**, **SQLAlchemy 2.0**, **Alembic**, and **PostgreSQL/SQLite**, with layered architecture, SOLID-inspired interfaces and reusable design patterns.

Designed as an e-commerce backend and foundation for future autonomous shopping agents. Current RAG endpoints are read-only; payment and notification providers are simulations.

---

## 🏗️ System Architecture & Clean Layering

Business domains (`auth`, `catalog`, `discounts`, `orders`) use routers, services, repositories and domain entities. Dependency injection separates HTTP from SQL access; services still use framework schemas/exceptions, and repositories manage commits:

```text
[ Client / AI Agent ]
         │  (HTTP JSON + OAuth2 Bearer Token)
         ▼
   [ router.py ]      ◄── HTTP Layer only (validates via schemas.py)
         │  (wired via app/core/dependencies.py — Composition Root)
         ▼
   [ service.py ]     ◄── Business Logic / Facade (uses pure entities.py)
         │  (depends ONLY on AbstractRepository — Dependency Inversion)
         ▼
 [ repository.py ]    ◄── Data Access Layer (maps SQLAlchemy models.py <-> entities.py)
         │
         ▼
[ SQLite / PostgreSQL ]
```

---

## 🧩 Design Patterns & SOLID Principles Applied

| Pattern / Principle | Where Applied | Problem Solved |
| :--- | :--- | :--- |
| **Clean Architecture & Repository** | `auth/`, `catalog/`, `discounts/`, `orders/` | Decouples SQLAlchemy (`models.py`) from business rules (`service.py`) via `AbstractRepository` + pure `@dataclass` Domain Entities (`entities.py`). |
| **Composition Root (DI)** | `app/core/dependencies.py` | Single place wiring concrete SQLAlchemy repositories into services so **zero routers** know which database is used. |
| **Strategy + Registry + Factory** | `app/discounts/` (`strategies.py`, `factory.py`) | Supports Percentage Coupons, Flat Vouchers, and Bank Offers (with expiry, `max_uses`, `min_order_amount`, and auto-picking the best offer) without algorithm-specific factory branches via `@register`. |
| **Strategy + Adapter + Factory + Registry** | `app/payments/` (`strategies.py`, `factory.py`) | Simulates Stripe (minor units), Razorpay (paise), and Cash on Delivery behind one `AbstractPaymentGateway` (`charge()` / `refund()`). |
| **State + Factory** | `app/orders/states.py` | Encapsulates order lifecycle rules (`Processing`, `Pending`, `Shipped`, `Delivered`, `Cancelled`) so cancellation rules require zero nested `if/else`. |
| **Prototype + Builder** | `app/notifications/invoice.py` | Clones a master `InvoicePrototype` in RAM (`copy.deepcopy`) and injects customer/order fields via a fluent `InvoiceBuilder`. |
| **Decorator** | `app/notifications/decorators.py` | Dynamically stacks `EmailNotifierDecorator`, `SMSNotifierDecorator`, and `WhatsAppNotifierDecorator` over `BaseNotifier` in any combination without class explosion. |
| **Observer (Pub/Sub)** | `app/core/events.py`, `app/notifications/subscribers.py` | Decouples `OrderService` from `notifications/`: checkout publishes `"order_placed"`, and subscribers build invoice text & print simulated alerts. |
| **Facade** | `app/orders/service.py` (`OrderService.checkout`) | Orchestrates Cart, Stock Validation, Best Discount, simulated Payment Gateway, Order Creation, and Event Publishing across explicit commit boundaries. |
| **Dual-Token Auth (HttpOnly + DB)** | `app/auth/` | Short-lived **10-min Access Token** (stateless Bearer) + **7-day Refresh Token** (stored in `HttpOnly` Cookie, SHA-256 hashed in `user_refresh_tokens` for per-device revocation). |
| **Hybrid SQL-JSON** | `app/catalog/models.py` | ACID relational columns (`price`, `stock`, `ForeignKey`) paired with a flexible `JSON` `attributes` column for diverse product specs. |

---

## 📂 Project Directory Structure

```text
ecommerce-platform/
├── alembic/                      # Async Alembic migrations & versions
├── app/
│   ├── main.py                   # FastAPI entrypoint & startup subscriber registration
│   ├── core/
│   │   ├── config.py             # Singleton Pydantic settings & dynamic DB path
│   │   ├── database.py           # Async SQLAlchemy engine & session factory
│   │   ├── dependencies.py       # Single Composition Root (DI wiring)
│   │   └── events.py             # Singleton Observer / Pub-Sub EventBus
│   ├── ai/                       # LLM, indexing, ingestion, query, retrieval, ranking, RAG
│   ├── auth/                     # entities, models, schemas, security, repository, service, router
│   ├── catalog/                  # entities, models, schemas, repository, service, router
│   ├── discounts/                # entities, models, schemas, factory, strategies, repository, service, router
│   ├── payments/                 # factory (AbstractPaymentGateway + Registry), strategies (COD, Stripe, Razorpay)
│   ├── notifications/            # invoice (Prototype + Builder), decorators (Email/SMS/WhatsApp), subscribers
│   └── orders/                   # entities, models, schemas, states, repository, service, router
├── tests/                        # Isolated Pytest suite (in-memory SQLite + Dependency Overrides)
├── requirements.txt
└── README.md
```

---

## 🚀 Quick Start (Local Setup)

```powershell
# 1. Clone the repository
git clone https://github.com/tanvidhola-ux/agentic-ecommerce-platform.git
cd agentic-ecommerce-platform

# 2. Create & activate virtual environment
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1

# 3. Install dependencies
pip install -r requirements.txt

# 4. Run database migrations
alembic upgrade head

# 5. Launch server
uvicorn app.main:app --reload
```

* **Interactive Swagger UI:** `http://127.0.0.1:8000/docs`

---

## Semantic product search (read-only)

This feature ranks catalog products by semantic similarity using a pretrained
Sentence Transformer, while SQL remains authoritative for price, availability,
and inventory. No generative LLM is required for this search.

### Build the index and run

Install the dependencies from `requirements.txt` and run migrations first.
With the API server **stopped**:

```bash
# Optional: populate a local development catalog
python seeds_products.py

# Build or reconcile the derived vector index
python -m scripts.reindex_products

# Start one local API process
uvicorn app.main:app --reload
```

The first indexing run downloads the pretrained model if it is not cached.
The new collection `ecommerce_products_v2` is stored in the ignored
`qdrant_data_v2/` directory by default; the old index is not used. Back up
any pre-existing local `qdrant_data/` before checking out changes that
untrack its generated metadata. Product data in SQL is not deleted or migrated.
Reindexing is repeatable and removes orphan points.

### Search API

```bash
curl -G http://localhost:8000/api/v1/catalog/semantic-search \
    --data-urlencode 'q=something to keep my coffee hot' \
    --data-urlencode 'limit=5' \
    --data-urlencode 'max_price=2000'
```

Optional filters: `brand`, `category_slug`, `min_price`, `max_price`,
`in_stock_only` (defaults to true), and `min_score` (-1 to 1).
The API returns the live product fields plus a cosine relevance score, not a
calibrated probability of relevance. Disabled products are excluded.
Set explicit budget filters for this endpoint; the separate product RAG endpoint extracts brand and budget from text.

### Configuration and limitations

| Environment variable | Default |
| --- | --- |
| EMBEDDING_MODEL | sentence-transformers/all-MiniLM-L6-v2 |
| QDRANT_COLLECTION | ecommerce_products_v2 |
| QDRANT_PATH | project-root/qdrant_data_v2 |
| QDRANT_URL | empty (local disk mode) |
| OLLAMA_URL | http://localhost:11434 |
| OLLAMA_MODEL | qwen2.5:7b |

Use the same embedding model for query and product embeddings. Switching models
requires reindexing; use a new collection when changing vector dimensions.
The vector index stores product IDs, content hashes and model identifiers, not
authoritative prices or stock. SQL filters the eligible products before vector
ranking; this small-catalog implementation materializes eligible products in
memory. Larger catalogs need an optimized candidate strategy.

Product create/update/delete events attempt to synchronize the search index.
Only semantic-content changes trigger re-embedding. Synchronization is
best-effort (not a durable queue); if indexing fails or data is written outside
the catalog service, rerun the reindex command. A future transactional outbox
or worker should provide retries and durable synchronization.

Local disk Qdrant is intended for a single process. Do not run a separate
indexer against the same local directory while the API holds it open. Configure
a separate Qdrant server via `QDRANT_URL` for multi-process deployments.
The local mode is an initial retrieval prototype, not a benchmark of a
production HNSW index.

`POST /api/v1/ai/chat` remains a separate authenticated Ollama experiment.
It is not grounded in retrieved catalog results. Use the separate grounded
product and document RAG endpoints described below.

---

## 🧪 Automated Testing

```powershell
pytest -v
```

Uses ephemeral `:memory:` SQLite + FastAPI `dependency_overrides` for fast, isolated integration tests.

---

## AI Retrieval System

The platform implements a read-only product retrieval
pipeline combining semantic and lexical search.

### Components

| Component | Technology |
|---|---|
| Embedding model | all-MiniLM-L6-v2 |
| Vector database | Qdrant |
| Vector similarity | Cosine similarity |
| Keyword retrieval | BM25 |
| Rank fusion | Reciprocal Rank Fusion (RRF) |
| Metadata filtering | SQL database |
| Evaluation | Custom Python metrics |

### Retrieval Architecture

Customer Query
    |
    v
SQL Metadata Filtering
    |
    +---- Semantic Search (Qdrant)
    |
    +---- Keyword Search (BM25)
    |
    v
Reciprocal Rank Fusion
    |
    v
Ranked Products

### Search Endpoints

- GET /api/v1/catalog/semantic-search
- GET /api/v1/catalog/hybrid-search

### Retrieval Evaluation

Run the evaluator against a running backend with
the indexed development catalog:

    python -m evaluation.evaluate_search

Initial benchmark results (4 manually labeled queries):

| Metric | Semantic | BM25 | Hybrid |
|---|---:|---:|---:|
| Precision@5 | 0.30 | 0.30 | 0.30 |
| Recall@5 | 1.00 | 1.00 | 1.00 |
| MRR@5 | 1.00 | 1.00 | 1.00 |
| NDCG@5 | 1.00 | 1.00 | 1.00 |
| Hit Rate@5 | 1.00 | 1.00 | 1.00 |

These preliminary results do not demonstrate the
superiority of any retrieval method. A larger and
more diverse evaluation dataset is required.

### Current Limitations

- Local Qdrant mode is used for prototyping.
- BM25 corpus is rebuilt for each search request.
- Product attribute filtering remains limited.
- Keyword tokenization is currently ASCII-based.
- Cross-encoder reranking is available, but its effect on retrieval quality
  needs evaluation on a larger dataset.
- Agentic tool calling is a subsequent milestone.


## AI Module Architecture

The AI layer is organized by responsibility, while the HTTP API and the SQL
catalog remain unchanged:

```text
app/ai/
  router.py, schemas.py              # HTTP boundary and data contracts
  llm/
    client.py, prompts.py           # Ollama adapter and system prompts
  indexing/
    embeddings.py, vector_store.py # Lazy shared model, Qdrant client, lock
    product_index.py               # Product IDs, incremental index operations
    knowledge_index.py             # Document chunks and collection
    subscribers.py                 # Product-upsert/delete event subscribers
  ingestion/
    loader.py, chunker.py          # Read Markdown and split by section heading
  query/
    product_query.py               # Structured product search parameters
    decomposition.py               # LLM retrieval planner and focused subqueries
    expansion.py                   # Alternative wording for one requirement
  retrieval/
    products/
      semantic.py, keyword.py, hybrid.py, reranked.py
    documents/
      base.py                      # Strategy ABC and request/result contracts
      backend.py                   # Shared search and final reranking/dedup
      direct.py                    # One dense search
      decomposition.py             # One candidate group per requirement
      multi_query.py               # Equivalent queries + rank fusion
      selector.py                  # Mode, LLM planning, bounded fallback policy
      registry.py                  # Strategy name -> concrete class
      factory.py                   # Instantiate the selected class only
      pipeline.py                  # Initialize, dispatch, and finalize retrieval
  ranking/
    fusion.py, reranker.py         # Shared RRF and cached cross-encoder
  rag/
    product.py, document.py        # Retrieval, augmentation and generation
```

The document pipeline uses Strategy, Factory and Registry. Each concrete
`RetrievalStrategy` implements an asynchronous `retrieve(request)` method
with a common `RetrievalResult`. The selector chooses a plan. The factory
looks up a class in `STRATEGY_REGISTRY` and initializes only the selected
strategy, injecting the shared backend and LLM client. Strategies decide
how to search, and the backend ranks the candidate groups. The pipeline
allows at most one direct-to-multi-query fallback before final reranking.
`DocumentRAGService` creates `DocumentRetrievalPipeline(llm)` directly
and calls `pipeline.retrieve(question)`; no extra builder or pass-through
method is required. The pipeline creates its selector, backend and factory
in its constructor. Tests may supply an alternate backend, selector or
class registry without changing production retrieval logic.

New strategies can implement the interface and be added to the
class registry in `retrieval/documents/registry.py`. To expose a new named strategy,
also extend the allowed strategy names, selection policy and planner prompt as
appropriate. A new strategy does not require rewriting the generation service.

Product and document indexing share the same lazily initialized embedding
model, Qdrant client and lock **within each process**. The existing product
and knowledge collection names, embedding inputs and document chunk IDs are
preserved; moving code does not require deleting data or rebuilding the index.
The two collections remain separate. Product writes still use the event bus
to update the catalog index. The cross-encoder is shared by product and document
reranking. Optional product reranking now initializes its retriever with the
catalog service.

Old AI module paths have moved. Any local experiments or notebooks that import
the old paths must update to the new ones. The supported indexing commands
continue to work, and the document chunk preview is now:

```powershell
python -m app.ai.ingestion
```

The API paths and existing request bodies remain the same. Document RAG adds
retrieval diagnostics as described below.

## Document RAG: Adaptive Retrieval

Product RAG (`POST /api/v1/ai/rag`) retrieves live catalog data.
Document RAG (`POST /api/v1/ai/document-rag`) retrieves indexed policy
sections, then generates an answer with source citations via Ollama.

Index Markdown policy files before using document RAG:

```powershell
python -m scripts.index_knowledge_base
```

For local Qdrant storage, stop the API before running this script. Existing
chunks are reused when their content hash and embedding model are unchanged.
Only added/modified chunks are embedded; deleted chunks are removed.
If you previously indexed documents without embedding-model metadata, run the
indexer once to update those points.

### Retrieval modes

Set these environment variables in the PowerShell session that starts the API
(or change the defaults in `app/core/config.py`), then restart the API:

```powershell
$env:DOCUMENT_RAG_RETRIEVAL_MODE = "auto"
$env:DOCUMENT_RAG_USE_DECOMPOSITION = "true"
$env:DOCUMENT_RAG_USE_RERANKER = "true"
# Optional: set DOCUMENT_RAG_MULTI_QUERY_MIN_SCORE only after evaluation.
# Leaving it unset disables low-similarity fallback.
```

| Mode | How it works |
|---|---|
| `auto` (default) | Structured LLM planner chooses a strategy; known policy-topic rules help recover missed requirements. |
| `direct` | Search the original question once; skip the planner. |
| `decomposition` | Extract distinct requirements, search each separately, and deduplicate their selected chunks; one requirement falls back to direct. |
| `multi_query` | Generate up to two alternative phrasings of the same information need, retain the original question, and fuse rankings with RRF. |

In auto mode a question with multiple independent requirements takes precedence
over multi-query expansion, unless decomposition is disabled. For a direct
search, no results (or a top cosine similarity below an explicitly configured
threshold) triggers multi-query fallback. The original results are reused.
A low similarity score is not a calibrated confidence measure; tune a
threshold on labeled policy queries before enabling that fallback.

Examples of expected strategies (the model's actual selection can vary):

- Direct: "How long does refund processing take?"
- Decomposition: "Can I return a laptop after six days without its original
  packaging, and when will my refund arrive?"
- Multi-query: "When will I get my money back?"

Optional cross-encoder reranking ranks up to ten candidates per single-query
search or fused result, selecting three final chunks. For decomposition it
selects up to two per requirement before deduplication, preserving coverage
of different topics rather than fusing their unrelated ranks.

The response retains `answer` and `sources` and adds
`retrieval.strategy`, `retrieval.search_queries`, and `retrieval.reason`.
Each source's `score` is the cosine similarity from its
`retrieval_query` (the first search that returned it for fused results).
`rrf_score` is the rank-fusion score, and `reranker_score` is the
cross-encoder score if reranking was enabled. They are not probabilities.
The final generation prompt uses the original question and retrieved text,
not these diagnostic scores.

The shared model and vector client are reused. Auto routing and expansion
can add LLM calls and retrieval latency. The model-based planner and a small
set of policy-specific rules do not guarantee correct routing or faithful
answers; citation and retrieval evaluations are still needed.

```powershell
python -m pytest tests/test_document_retrieval.py tests/test_ai_architecture.py -q
```

## 🗺️ Next Phases (Agentic AI Roadmap)
* **Phase 7–10:** Modern LLM Fundamentals (RTX 5070 local models), Semantic Product Search (Vector DB), and RAG over product specs/FAQs.
* **Phase 11–16:** Autonomous Shopping Agents from scratch, LangGraph, Model Context Protocol (MCP) tool servers, Multi-Agent orchestration, and Evaluation/Guardrails.
