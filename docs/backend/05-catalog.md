# 05. Catalog and live product data

[Guide index](../README.md)

## Components

| Source | main symbols |
| --- | --- |
| [models.py](../../app/catalog/models.py) | Category, Product |
| [entities.py](../../app/catalog/entities.py) | CategoryEntity, ProductEntity, is_in_stock |
| [schemas.py](../../app/catalog/schemas.py) | CategoryCreate/Out/DetailOut, ProductCreate/Update/Out/DetailOut |
| [repository.py](../../app/catalog/repository.py) | AbstractCatalogRepository, SQLAlchemyCatalogRepository, entity mappers |
| [service.py](../../app/catalog/service.py) | CatalogService |
| [router.py](../../app/catalog/router.py) | public category/product reads, admin writes, AI search endpoints |

Category is a one-to-many parent of products. Slugs have unique SQL constraints; product creation requires a valid category. Flexible spec JSON e.g. RAM/GPU allows a shared model across categories.

```mermaid
flowchart TD
    A[Admin product/category mutation] --> Auth[require_admin]
    Auth --> Router[Catalog router]
    B[Public catalog read] --> Router
    Router --> S[CatalogService]
    S --> R[SQLAlchemyCatalogRepository]
    R --> DB[(SQL)]
    S --> E[EventBus]
    E --> V[Product index subscriber]
    V --> Q[(Product Qdrant)]
    Router --> Search[Semantic, hybrid, reranked services]
    Search --> S
    Search --> Q
```

## Creation/update/delete sequence

```mermaid
sequenceDiagram
    actor A as Admin
    participant R as catalog/router.py
    participant S as CatalogService
    participant P as SQLAlchemyCatalogRepository
    participant DB as SQL
    participant B as EventBus
    participant I as Product indexing subscriber
    A->>R: POST /catalog/products
    R->>S: create_product(ProductCreate)
    S->>P: get_category_by_id and get_product_by_slug
    P->>DB: SELECT
    S->>P: create_product(ProductEntity)
    P->>DB: INSERT, commit, refresh
    P-->>S: persisted ProductEntity with ID
    S->>B: publish(product_upserted, saved fields)
    B->>I: handle_product_upserted(payload)
    I->>I: upsert via worker thread
    Note over I: On vector failure, log; do not undo SQL write
    B-->>S: completed
    S-->>R: ProductEntity
    R-->>A: ProductOut JSON
```

Update calls `data.model_dump(exclude_unset=True)`, so only supplied fields are passed to repository. Repository checks editable fields, commits and refreshes; missing product returns 404. Then service publishes the complete persisted semantic fields, not just the changed input. Delete commits SQL and publishes product_deleted with ID. Category creation checks duplicate name/slug and saves; reads can load nested product/category details using selectinload.

## Normal listing flow

`GET /api/v1/catalog/products?category_slug=laptops&max_price=80000&in_stock_only=true&sort=price_asc`

1. Router calls CatalogService.list_products with filters.
2. Repository builds SQL SELECT. Category uses a join; search is substring ILIKE on name/description, brand uses ILIKE, prices use numeric comparisons, in-stock filter requires available and stock > 0.
3. Sort SQL by price or newest default, materialize rows and map to entities.
4. Optional attr_key/attr_value filter matches case-insensitive string values in Python.
5. Slice page/limit in Python; internal callers with limit=None receive all eligible rows.

This is not BM25, embedding search or ANN. Catalog listing is also used as the deterministic filter stage of AI product search.

## Rebuild and extend

- Create ORM and dataclass models, migrations, schemas; implement mappers in repository.
- Implement validation in service and auth guards at routes. Then add event publication after successful writes.
- Extend a product spec by updating attributes without a new dedicated field. For high-selectivity filtering on a known attribute, consider normalized SQL columns / JSON indexes.
- Test unique slugs, filters before pagination, partial updates, admin ownership and event payloads. `python -m pytest tests/test_catalog_cart.py tests/test_semantic_search.py -q`.

Limitations: ordinary pagination materializes all rows; move eligible filtering and pagination into DB for large catalogs. Brand pattern matching and null update handling deserve validation, and update category FK/existence checks rely more on persistence than the creation path. Both price changes and inventory changes are fetched live for AI; semantic index is derived and best effort. See [indexing](../ai/10-indexing.md).
