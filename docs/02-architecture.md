# 02. System architecture and dependency flow

[Guide index](README.md)

## High-level design

A modular monolith means all HTTP domain modules execute in one FastAPI process, with internal Python calls. It does not mean every component owns a separate server. Ollama and optional PostgreSQL/Qdrant server are infrastructure services.

```mermaid
flowchart TD
    Client[Swagger or HTTP client] --> API[FastAPI app.main]
    API --> Auth[Auth]
    API --> Catalog[Catalog]
    API --> Orders[Cart and orders]
    API --> Discounts[Discounts]
    API --> AI[AI router]
    Auth --> SQL[(SQL)]
    Catalog --> SQL
    Orders --> SQL
    Discounts --> SQL
    Orders --> Discounts
    Orders --> Pay[Payment gateway simulations]
    Orders --> Bus[In-process EventBus]
    Catalog --> Bus
    Bus --> Notify[Invoice and console notifications]
    Bus --> Index[Product vector indexing]
    AI --> Catalog
    AI --> Retrieval[Product and document retrievers]
    Retrieval --> Embed[Shared MiniLM]
    Retrieval --> Vector[(Qdrant)]
    Index --> Embed
    Index --> Vector
    Retrieval --> Rank[Cross-encoder]
    AI --> LLM[Ollama]
    Policy[Markdown policy files] --> Job[Offline document indexer]
    Job --> Vector
```

The catalog routes also expose three product retrieval endpoints. AI routes accept read-only questions; they cannot call order mutations. SQL, not model output, controls permissions, inventory, totals and orders.

## Layers and objects

| File in a domain | Responsibility | Example |
| --- | --- | --- |
| models.py | SQLAlchemy persistence shape / relationships | Product (row) |
| entities.py | Pure Python dataclasses, business properties | ProductEntity.is_in_stock |
| schemas.py | HTTP validation and output shape | ProductCreate, ProductOut |
| repository.py | Abstract contract + concrete SQL implementation and mapping | AbstractCatalogRepository, SQLAlchemyCatalogRepository |
| service.py | Domain orchestration/rules | CatalogService |
| router.py | HTTP route, request dependencies, response model | list_products |

These layers improve testability, although the current services still import Pydantic schemas and FastAPI HTTPException, and repositories commit. This is a layered architecture inspired by Clean Architecture, not strict framework isolation.

```mermaid
classDiagram
    class AbstractCatalogRepository {
      <<abstract>>
      +list_products()
      +create_product()
    }
    class SQLAlchemyCatalogRepository {
      +db
      +_to_product_entity()
      +list_products()
      +create_product()
    }
    class CatalogService {
      +repo
      +list_products()
      +create_product()
    }
    class ProductEntity {
      +is_in_stock()
    }
    AbstractCatalogRepository <|-- SQLAlchemyCatalogRepository
    CatalogService --> AbstractCatalogRepository : injected
    SQLAlchemyCatalogRepository --> ProductEntity : maps rows
```

## Composition root

Read [app/core/dependencies.py](../app/core/dependencies.py), [database.py](../app/core/database.py), [main.py](../app/main.py).

`get_catalog_service(db=Depends(get_db_session))` constructs `CatalogService(SQLAlchemyCatalogRepository(db))`. The route receives that object, not a SQL connection or singleton service. Similarly `get_order_service` builds an order repo, catalog repo and discount service on the injected session. FastAPI normally caches repeated dependency calls within one request. Authentication gets an AuthService with an auth repository. `get_current_user` resolves the Bearer token; `require_admin` adds authorization.

```mermaid
sequenceDiagram
    actor C as Client
    participant F as FastAPI
    participant D as dependencies.py
    participant DB as get_db_session
    participant R as SQLAlchemyCatalogRepository
    participant S as CatalogService
    participant SQL as SQL database
    C->>F: GET /api/v1/catalog/products
    F->>D: resolve get_catalog_service
    D->>DB: get session
    DB-->>D: AsyncSession
    D->>R: construct(session)
    D->>S: construct(repository)
    D-->>F: CatalogService instance
    F->>S: list_products(filters)
    S->>R: list_products(filters)
    R->>SQL: execute SELECT
    SQL-->>R: ORM rows
    R-->>S: ProductEntity list
    S-->>F: entities
    Note over F,DB: Pydantic serializes output; dependency commits or rolls back remaining work and closes session
    F-->>C: product JSON
```

The session provider's commit/rollback is not a global transaction guarantee: many repositories commit earlier. See [database](03-database.md).

## Startup and lifetime

| Lifetime | Objects |
| --- | --- |
| Per application process | Settings, async engine, session factory, EventBus, class registries |
| Lazy per process | VectorResources, QdrantSemanticIndex, cross-encoder |
| Per request/dependency | AsyncSession, service and repository instances |
| Per DocumentRAGService | OllamaClient if not injected, DocumentRetrievalPipeline and its selector/backend/factory |
| Per selected strategy | Concrete strategy object from factory |
| Per query | Embedding vectors, plans, candidate groups, ranked results and LLM messages |

`main.py` imports payment/discount strategies so decorators register classes, registers event handlers, creates the FastAPI app and includes routers. This is module import initialization, not a durable service startup job. Models are lazy; they are not loaded merely by importing app.main.

## Why these choices?

| Choice | Reason at current size | Alternative / when |
| --- | --- | --- |
| FastAPI + async Python | Validation, OpenAPI, awaitable SQL/HTTP | Django/DRF when built-in admin/ORM ecosystem is primary |
| Modular monolith | Simple local debugging and shared DB transactions | Services with independent scaling when boundaries and operational need justify them |
| SQLAlchemy + Alembic | Async repositories and explicit schema migrations | Django ORM within Django; direct SQL for narrowly optimized queries |
| SQLite | Easy standalone development | PostgreSQL for multi-user concurrency and stronger deployment controls |
| Qdrant + SQL | Dedicated vector search while retaining transactional source of truth | pgvector for single DB operations; FAISS for local vector-only indexing |
| Ollama | Local generation and easy model swapping through an adapter | Hosted provider for managed compute; change adapter and validate structured output behavior |

The choices are pragmatic design decisions, not proof that alternatives are inferior. Keep domain rules deterministic even after introducing agents.
