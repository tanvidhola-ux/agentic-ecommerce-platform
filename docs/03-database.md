# 03. Data and persistence

[Guide index](README.md)

## Entity relationship diagram

This shows current ORM relationships and key fields, not every column. See models.py in auth, catalog, discounts and orders, and migration files for exact columns and constraints.

```mermaid
erDiagram
    USERS ||--o| USER_PROFILES : has
    USERS ||--o{ USER_ADDRESSES : owns
    USERS ||--o{ USER_REFRESH_TOKENS : owns
    USERS ||--o| CARTS : owns
    USERS ||--o{ ORDERS : places
    USERS ||--o{ CHECKOUT_IDEMPOTENCY_RECORDS : claims
    CATEGORIES ||--o{ PRODUCTS : classifies
    CARTS ||--o{ CART_ITEMS : contains
    PRODUCTS ||--o{ CART_ITEMS : referenced_by
    ORDERS ||--o{ ORDER_ITEMS : contains
    PRODUCTS o|--o{ ORDER_ITEMS : referenced_by
    ORDERS o|--o| CHECKOUT_IDEMPOTENCY_RECORDS : completed_order
    USERS {
      int id PK
      string email UK
      string hashed_password
      boolean is_admin
    }
    USER_PROFILES {
      int id PK
      int user_id FK, UK
    }
    USER_ADDRESSES {
      int id PK
      int user_id FK
      boolean is_default
    }
    USER_REFRESH_TOKENS {
      int id PK
      int user_id FK
      string token_hash UK
      datetime expires_at
      boolean is_revoked
    }
    CATEGORIES {
      int id PK
      string slug UK
    }
    PRODUCTS {
      int id PK
      int category_id FK
      string slug UK
      decimal price
      int stock
      json attributes
      boolean is_available
    }
    CARTS {
      int id PK
      int user_id FK, UK
    }
    CART_ITEMS {
      int id PK
      int cart_id FK
      int product_id FK
      int quantity
    }
    ORDERS {
      int id PK
      int user_id FK
      string order_id UK
      string idempotency_id
      decimal total_price
      string shipping_address
      string order_status
      string payment_status
    }
    ORDER_ITEMS {
      int id PK
      int order_id FK
      int product_id FK
      decimal price_at_purchase
      int quantity
    }
    CHECKOUT_IDEMPOTENCY_RECORDS {
      int id PK
      int user_id FK
      string idempotency_key
      string request_fingerprint
      string status
      int order_id FK, UK
      datetime lease_expires_at
    }
    DISCOUNTS {
      int id PK
      string code UK
      string discount_type
      float value
      int times_used
      int max_uses
    }
```

Key details:

- Product attributes use JSON for category-specific specs. Price, stock and relationships remain relational.
- Cart prices are live from linked Product. Order items snapshot purchase price, not product name; if a product is deleted, the nullable order-item product FK is designed to be set null and the mapper shows "Deleted Product".
- Order shipping address is a copied string. Later address edits do not rewrite historical orders.
- Cart has a unique user_id. Order uniqueness is scoped to (user_id, idempotency_id), and claim uniqueness to (user_id, idempotency_key); claim order_id is also unique.
- Discounts are standalone records; current order rows do not store a foreign key to the applied discount.
- UserProfile exists in ORM, but no profile-management HTTP endpoint is present.
- Product/order prices use Numeric(10,2) and Decimal arithmetic in order entities. Discount fields and several output schemas are still floats; avoid claiming end-to-end exact monetary representation.
- Foreign keys define intended cascades/set-null; SQLite FK enforcement must be verified/configured before relying on them in deployment.

## SQL vs Qdrant

| Store | Source / point identity | Purpose |
| --- | --- | --- |
| SQLite or PostgreSQL | SQL IDs and relationships | Authoritative state |
| Product Qdrant collection | Point ID equals product.id | Derived semantic ranking, payload has text_hash and embedding_model |
| Knowledge Qdrant collection | UUID5 of chunk_id | Derived policy search, payload includes section, source, text, hashes and model |
| Markdown files | filename and heading position | Source of policy evidence |

Both collections are rebuildable; do not treat them as financial or inventory records. See [indexing](ai/10-indexing.md).

## Transaction boundaries

`get_db_session()` yields an AsyncSession; commits remaining work on success, rolls back on exception and closes. Repositories often call commit earlier. Catalog CRUD commits before publishing vector events. Checkout claim acquisition, order creation, claim completion and coupon usage involve separate commits. Within order creation, conditional stock decrements, cart deletions and order items commit together. Cancellation conditionally updates state and restocks in one commit.

A SQL transaction cannot automatically undo an external payment or vector write. Present mock payment flow needs real-provider reconciliation, reservation/compensation, reliable outbox and concurrency hardening before production.

## Migrations

[alembic/env.py](../alembic/env.py) loads ORM metadata; [alembic/versions](../alembic/versions/) contains schema history. Run `alembic upgrade head`, not individual migration scripts. Current head removes checkout preview records. For a new model change:

```powershell
alembic revision --autogenerate -m "describe schema change"
# Review the generated upgrade/downgrade and test against a disposable database
alembic upgrade head
alembic current
```

Tests create tables from ORM metadata in memory, so migration correctness needs an additional migration smoke test on a clean database and upgrade path.
