# 🛒 Agentic E-Commerce Platform Backend

An enterprise-grade, asynchronous **Modular Monolith** built with **FastAPI**, **SQLAlchemy 2.0**, **Alembic**, and **PostgreSQL/SQLite**, following **Clean Architecture**, **SOLID Principles**, and **Production Design Patterns**.

Designed to run independently as a full e-commerce backend and serve as the deterministic transactional tool-server for **Autonomous Shopping AI Agents**.

---

## 🏗️ System Architecture & Clean Layering

Every business domain (`auth`, `catalog`, `discounts`, `orders`) is strictly decoupled into pure layers so **HTTP routers have zero SQLAlchemy/database imports** and **business services depend only on abstract interfaces**:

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
| **Strategy + Registry + Factory** | `app/discounts/` (`strategies.py`, `factory.py`) | Supports Percentage Coupons, Flat Vouchers, and Bank Offers (with expiry, `max_uses`, `min_order_amount`, and auto-picking the best offer) with **zero `if/else`** via `@register`. |
| **Strategy + Adapter + Factory + Registry** | `app/payments/` (`strategies.py`, `factory.py`) | Adapts Stripe (cents), Razorpay (paise), and Cash on Delivery behind one `AbstractPaymentGateway` (`charge()` / `refund()`). |
| **State + Factory** | `app/orders/states.py` | Encapsulates order lifecycle rules (`Processing`, `Pending`, `Shipped`, `Delivered`, `Cancelled`) so cancellation rules require zero nested `if/else`. |
| **Prototype + Builder** | `app/notifications/invoice.py` | Clones a master `InvoicePrototype` in RAM (`copy.deepcopy`) and injects customer/order fields via a fluent `InvoiceBuilder`. |
| **Decorator** | `app/notifications/decorators.py` | Dynamically stacks `EmailNotifierDecorator`, `SMSNotifierDecorator`, and `WhatsAppNotifierDecorator` over `BaseNotifier` in any combination without class explosion. |
| **Observer (Pub/Sub)** | `app/core/events.py`, `app/notifications/subscribers.py` | Decouples `OrderService` from `notifications/`: checkout publishes `"order_placed"` / `"order_cancelled"`, and subscribers build invoices & send alerts automatically. |
| **Facade** | `app/orders/service.py` (`OrderService.checkout`) | Single transactional method orchestrating Cart, Stock Validation, Best Discount, Payment Gateway, Order Creation, and Event Publishing. |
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
│   ├── ai/                       # semantic index, retrieval service, schemas, local chat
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
Set explicit budget filters; free-text price extraction is not implemented yet.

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
It is not yet grounded in retrieved catalog results. Next: retrieval evaluation,
hybrid retrieval, reranking, and then RAG and tool calling.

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
- Cross-encoder reranking is not implemented.
- LLM-grounded RAG and agentic tool calling are
  planned for subsequent milestones.


## 🗺️ Next Phases (Agentic AI Roadmap)
* **Phase 7–10:** Modern LLM Fundamentals (RTX 5070 local models), Semantic Product Search (Vector DB), and RAG over product specs/FAQs.
* **Phase 11–16:** Autonomous Shopping Agents from scratch, LangGraph, Model Context Protocol (MCP) tool servers, Multi-Agent orchestration, and Evaluation/Guardrails.
