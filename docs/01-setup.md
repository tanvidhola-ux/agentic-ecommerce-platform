# 1. Setup and API examples

[Back to project](../README.md)

## Install and run

Install Python 3.12, Git and Ollama. Run the following in PowerShell. The embedding model and reranker download on first use if they are not already cached.

```powershell
git clone https://github.com/tanvidhola-ux/agentic-ecommerce-platform.git
cd agentic-ecommerce-platform
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt

# Use a strong, private development signing secret; don't commit it.
$env:SECRET_KEY = [guid]::NewGuid().ToString("N") + [guid]::NewGuid().ToString("N")
alembic upgrade head
python seeds_products.py
python -m scripts.reindex_products
python -m app.ai.ingestion
python -m scripts.index_knowledge_base

# If Ollama is not already serving, start it separately (ollama serve).
ollama pull qwen2.5:7b
python -m scripts.smoke_test_llm
python -m uvicorn app.main:app --reload
```

Swagger: http://127.0.0.1:8000/docs

- Alembic creates the SQL tables. The seed script only adds missing products and categories.
- Product indexing builds Qdrant from SQL. The policy index reads Markdown files in knowledge_base.
- The backend can run without Ollama, but AI generation cannot.
- Stop the API before indexing with the same local Qdrant directory. Use one local API process.
- Use a development database and keep credentials out of Git.

## Settings

[app/core/config.py](../app/core/config.py) creates the Settings object when the app starts. Set environment variables before starting the API. Restart to apply changes. The app does not automatically load a .env file.

| Name | Default / meaning |
| --- | --- |
| DATABASE_URL | sqlite+aiosqlite:/// absolute project-root/local_store.db; for PostgreSQL use postgresql+asyncpg:// with private credentials |
| SECRET_KEY | insecure development default; override before any shared deployment |
| ALGORITHM | HS256 |
| COOKIE_SECURE | false for local HTTP; true for HTTPS deployment |
| API_V1_STR | /api/v1 |
| EMBEDDING_MODEL | sentence-transformers/all-MiniLM-L6-v2 |
| RERANKER_MODEL | cross-encoder/ms-marco-MiniLM-L6-v2 |
| QDRANT_PATH | absolute project-root/qdrant_data_v2 |
| QDRANT_URL | empty = embedded disk; set to a configured server URL for separate service |
| QDRANT_COLLECTION | ecommerce_products_v2 |
| QDRANT_KNOWLEDGE_COLLECTION | ecommerce_knowledge_v1 (must differ from product collection) |
| OLLAMA_URL | http://localhost:11434 |
| OLLAMA_MODEL | qwen2.5:7b |
| PRODUCT_RAG_USE_RERANKER | false; enables reranking for Product RAG and agent product search |
| DOCUMENT_RAG_USE_RERANKER | true |
| DOCUMENT_RAG_RETRIEVAL_MODE | auto; direct, decomposition, multi_query, hyde also accepted |
| DOCUMENT_RAG_MULTI_QUERY_MIN_SCORE | unset/None; optional cosine threshold from -1 to 1, calibrate on labeled queries |
| DOCUMENT_RAG_USE_EVIDENCE_EVALUATOR | true; find missing evidence |
| DOCUMENT_RAG_USE_ANSWER_VERIFIER | true; check the answer and retry once if needed |
| JUDGE_MODEL | unset; reuse configured OLLAMA_MODEL, or set an installed judge model |
| OLLAMA_TIMEOUT_SECONDS | 300; connection timeout 10s |

Auto mode can use decomposition without an extra setting. Restart the API after changing settings.

The actual access token lasts 10 minutes, despite the separate 60-minute setting. Override the default development SECRET_KEY before any shared deployment.

## Try the APIs in this order

All paths below start with /api/v1. Swagger lists every endpoint and its required fields. Use dummy data and a valid local test account.

### 1. Register and login

POST /auth/register:

```json
{"email":"learner@example.invalid","password":"local-example-password"}
```

POST /auth/login uses form fields username (email) and password. Use the returned access token in Swagger Authorize. Refresh or log in again when the access token expires. Call GET /auth/me to check your session.

POST /auth/addresses:

```json
{"full_name":"Demo User","phone_number":"0000000000","street_address":"10 Example Road","city":"Demo City","state":"Demo State","postal_code":"000000","country":"India","is_default":true}
```

### 2. Add and search a product

Admin only: POST /catalog/categories:

```json
{"name":"Practice Laptops","slug":"practice-laptops"}
```

POST /catalog/products (replace category_id with the ID you received):

```json
{"name":"Demo Notebook","slug":"demo-notebook","description":"Laptop for coding","brand":"Demo","price":52000,"stock":3,"is_available":true,"attributes":{"RAM":"16GB"},"category_id":1}
```

Try GET /catalog/products?max_price=80000 and GET /catalog/hybrid-search?q=laptop&max_price=80000.

### 3. Cart and order

POST /orders/cart/items (use an existing product ID):

```json
{"product_id":1,"quantity":1}
```

POST /orders/checkout, with header Idempotency-Key: demo-order-001:

```json
{"address_id":1,"payment_method":"cod"}
```

Use your own address ID. Retry with the same key to get the same order; use a new key for a new purchase. The payment is a simulation.

Optional admin coupon, POST /discounts/:

```json
{"code":"DEMO10","discount_type":"percentage","value":10,"max_cap":500,"min_order_amount":1000,"max_uses":10}
```

### 4. Ask the AI

POST /ai/rag:

```json
{"message":"Recommend an HP laptop under 80000"}
```

POST /ai/document-rag:

```json
{"message":"Can I return a laptop without its original packaging?"}
```

These require a valid access token. Product and policy RAG use separate data sources.

## All endpoints at a glance

Public = no token; User = valid access token; Admin = admin account; Cookie = refresh cookie.

| Method | Path (relative to /api/v1) | Auth | Request / response |
| --- | --- | --- | --- |
| POST | /auth/register | Public | UserCreate email/password -> UserOut (201) |
| POST | /auth/login | Public | OAuth2 form username=email/password -> access token + refresh cookie |
| POST | /auth/refresh | Cookie | refresh_token cookie -> new access token |
| GET | /auth/me | User | UserOut |
| POST | /auth/addresses | User | AddressCreate -> AddressOut (201) |
| GET | /auth/addresses | User | list AddressOut |
| POST | /auth/logout | Cookie optional | revoke present refresh token, clear cookie |
| POST | /auth/logout/all | User | revoke all user's refresh tokens |
| POST | /catalog/categories | Admin | CategoryCreate -> CategoryOut (201) |
| GET | /catalog/categories | Public | list CategoryOut |
| GET | /catalog/categories/{slug} | Public | CategoryDetailOut + products |
| POST | /catalog/products | Admin | ProductCreate -> ProductOut (201) |
| GET | /catalog/products | Public | filters, sort/page/limit -> list ProductOut |
| PUT | /catalog/products/{product_id} | Admin | ProductUpdate (supplied fields) -> ProductOut |
| DELETE | /catalog/products/{product_id} | Admin | no content (204) |
| GET | /catalog/products/{slug} | Public | ProductDetailOut |
| GET | /catalog/semantic-search | Public | q, brand, category_slug, price bounds, stock, limit, min_score -> list SemanticSearchHit |
| GET | /catalog/hybrid-search | Public | same except min_score -> list HybridSearchHit |
| GET | /catalog/reranked-search | Public | same except min_score -> list RerankedSearchHit |
| GET | /orders/cart | User | CartOut (may create empty cart) |
| POST | /orders/cart/items | User | CartItemCreate -> CartOut |
| PUT | /orders/cart/items/{item_id} | User | new_quantity query parameter -> CartOut |
| DELETE | /orders/cart/items/{item_id} | User | CartOut |
| POST | /orders/checkout | User | OrderCreate + Idempotency-Key header -> OrderOut (201) |
| GET | /orders/history | User | list OrderOut owned by user |
| GET | /orders/history/{order_tracking_id} | User | OrderOut owned by user |
| POST | /orders/history/{order_tracking_id}/cancel | User | cancelled or replayed OrderOut |
| PATCH | /orders/admin/{order_tracking_id}/status | Admin | OrderStatusUpdate -> OrderOut |
| GET | /discounts/ | Public | list active DiscountOut |
| POST | /discounts/ | Admin | DiscountCreate -> DiscountOut (201) |
| POST | /ai/chat | User | ChatRequest -> reply (not grounded) |
| POST | /ai/rag | User | ChatRequest -> RAGResponse (product) |
| POST | /ai/document-rag | User | ChatRequest -> DocumentRAGResponse (policy) |
| POST | /ai/agent | User | ConversationAgentResponse or pending approval |
| GET | /ai/conversations/{id}/approval | Owner | Review pending action |
| POST | /ai/conversations/{id}/approval | Owner | Explicit approve or reject |

The actual API schemas are in Swagger and each module's schemas.py. For example, cart updates use the cart item ID, not the product ID. Order history and cancellation use the returned public order_id, not the SQL row ID.

Next: [Backend](02-backend.md).


For the LangGraph upgrade, run pip install -r requirements.txt and alembic upgrade head before starting the API. AGENT_CHECKPOINT_PATH defaults to agent_checkpoints.sqlite. This AI database keeps conversation checkpoints and long-term preferences in separate tables; never commit it. See [Agent](06-agent.md) for approval examples.

## Memory upgrade

If upgrading from the earlier LangGraph patch:

1. Resolve or reject every pending approval in the old API. If an approval is
   already claimed and uncertain, inspect the cart/orders before attempting any
   recovery. The migration refuses to run while approvals remain.
2. Stop the API. Back up the SQL database (local_store.db by default),
   agent_checkpoints.sqlite and the Qdrant data directory. Use the configured
   paths if you changed them.
3. Apply the patch, install dependencies and run the migration:

```powershell
python -m pip install -r requirements.txt
alembic upgrade head
python -m scripts.migrate_preferences
python -m pytest -q
```

The one-time preference import re-embeds old Qdrant memory records into
SqliteStore. It keeps the original collection untouched as a rollback backup.
A completion marker prevents a second import from restoring forgotten memories.
Run it before using the new API. A failed import can be retried before the API
starts. Fresh installations do not need the legacy preference import.

Old SQL chat messages remain readable. On the first new turn in each old
conversation, they move into the checkpoint history. The old SQL rows are
retained as a backup, and **no new chat messages are written to that table**.
Do not drop the legacy table or Qdrant collection until you have verified the
migration and decided how to handle backups.

SqliteSaver and SqliteStore share AGENT_CHECKPOINT_PATH. The business database
stays at DATABASE_URL. Keep those two database paths separate. The default
embedding model is all-MiniLM-L6-v2 (384 dimensions); if you change models,
plan a memory re-embedding migration. Do not mix incompatible vectors.
AGENT_MEMORY_EMBEDDING_DIM must match the model. The store uses the sqlite-vec
extension supplied by langgraph-checkpoint-sqlite. Use a Python SQLite build
that permits loading extensions.

Start the API after the tests pass. Keep the AI SQLite file: deleting it
would delete both checkpoints and saved preferences. Back up both databases
together. Rollback to the old code requires restoring pre-upgrade backups;
new checkpoint-only chat turns cannot be read by the old SQL-only code.


## Upgrade to the native shopping agent

Before applying the patch, finish or reject all outstanding approvals using
the old server. Stop it and back up your business database and AI checkpoint
database (include SQLite sidecar files, if present). Then apply the patch and
run:

```powershell
python -m pip install -r requirements.txt
alembic upgrade head
python -m pytest -q
python -m uvicorn app.main:app --reload
```

The migration refuses to proceed if an old approval or active run remains.
There is no new table, and completed conversation history, preference memory,
product and policy indexes remain in their original databases. Do not delete
the AI database. Use the backups if you need to roll back.
