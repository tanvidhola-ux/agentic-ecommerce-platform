# 10. Embedding and indexing: product and policy

[Guide index](../README.md)

Indexing prepares searchable vectors before retrieval. An embedding is a numerical representation of text. Normalized MiniLM vectors are searched with cosine similarity. Query embeddings are generated on each search; document/product embeddings are reused.

## Product indexing

[product_index.py](../../app/ai/indexing/product_index.py) exposes product_text, QdrantSemanticIndex, get_index. Text includes name, brand, description, and sorted-key attribute JSON when present. Excludes price, stock, slug, image and category metadata. One product = one point, SQL product ID as Qdrant ID. Structured product records are already individual units, not long documents needing chunking.

```mermaid
flowchart TD
    SQL[(SQL catalog)] -->|reindex command| R[reconcile products]
    Event[product_upserted event] --> U[upsert]
    R --> U
    U --> T[product_text]
    T --> H[SHA-256 hash]
    U --> Old[Retrieve existing point payload]
    H --> Test{New hash or model?}
    Old --> Test
    Test -->|Yes| Model[model.encode changed texts in batch]
    Model --> Store[Qdrant upsert same IDs]
    Test -->|No| Skip[Skip embedding]
    R --> Stale[Scroll and delete orphan IDs]
    Deletion[product_deleted event] --> Del[Delete point by product ID]
    Store --> Q[(Product collection)]
    Stale --> Q
    Del --> Q
```

```mermaid
sequenceDiagram
    participant C as CatalogService
    participant B as EventBus
    participant H as AI subscriber
    participant I as QdrantSemanticIndex
    participant Q as QdrantClient
    participant M as shared model
    C->>B: product_upserted after SQL commit
    B->>H: handle_product_upserted(payload)
    H->>I: get_index().upsert([payload]) in threadpool
    I->>Q: ensure_collection; retrieve existing payloads
    I->>I: product_text + SHA-256, compare model name
    alt Changed
        I->>M: encode changed texts (batch_size=32, normalize)
        M-->>I: vectors
        I->>Q: upsert PointStruct (ID, vector, hash, model)
    else Same
        I-->>H: no new embedding
    end
```

ensure_collection validates dimensions and cosine metric; raises on incompatible collection. Upsert returns number embedded. reconcile processes batches of 128, scrolls current points then removes stale IDs; return value counts current SQL products, not changed embeddings. Price/stock update triggers event but unchanged hash skips embedding. Checkout adjusts stock directly; SQL filtering means current stock still controls search without a vector write. Out-of-band semantic SQL updates need reconciliation.

## Document ingestion

| File | Role |
| --- | --- |
| [loader.py](../../app/ai/ingestion/loader.py) | load_document reads UTF-8 Markdown |
| [chunker.py](../../app/ai/ingestion/chunker.py) | chunk_document splits by lines beginning with ## heading |
| [ingestion/__main__.py](../../app/ai/ingestion/__main__.py) | preview without model loading |
| [scripts/index_knowledge_base.py](../../scripts/index_knowledge_base.py) | load every top-level *.md in knowledge_base, collect and index |
| [knowledge_index.py](../../app/ai/indexing/knowledge_index.py) | content_hash, index_chunks, search_documents |

```mermaid
flowchart TD
    Docs[knowledge_base/*.md] --> Loader[load_document]
    Loader --> Chunk[chunk_document]
    Chunk --> Records[chunk_id, source, section, text]
    Records --> ID[UUID5 of chunk_id]
    Records --> Hash[SHA-256 of section + text]
    ID --> Check[Compare existing payload]
    Hash --> Check
    Check --> Changed{Hash or model changed?}
    Changed -->|Yes| E[Batch encode section plus text]
    E --> Q[(Knowledge collection)]
    Changed -->|No| Keep[Keep existing vector]
    Records --> Stale[Compute current ID set and delete missing points]
    Stale --> Q
```

Example input:

```markdown
# Return and Refund Policy

## Return Eligibility

Electronics can be returned within 7 days of delivery.

## Packaging Requirements

Returned products must include original packaging.
```

Example logical chunks:
```json
[
  {"chunk_id":"return_policy.md:1","source":"return_policy.md","section":"Return Eligibility","text":"Electronics can be returned within 7 days of delivery."},
  {"chunk_id":"return_policy.md:2","source":"return_policy.md","section":"Packaging Requirements","text":"Returned products must include original packaging."}
]
```

Qdrant point IDs are deterministic UUID5 from these source-position IDs, so an update replaces a point instead of duplicating it. Heading and content are embedded together, giving heading context. Actual payload keeps source and text for answer generation. A changed heading/text or embedding model triggers encode; old IDs not in current set deleted. Inserting or reordering sections can change position-based IDs and require many updates. Empty total chunk input is rejected to avoid wiping an index accidentally. Updating a file currently **does not fire a document event**; rerun script with API stopped in local mode.

```mermaid
sequenceDiagram
    actor D as Developer
    participant J as index_knowledge_base.main
    participant L as Loader / Chunker
    participant K as index_chunks
    participant V as VectorResources
    participant Q as QdrantClient
    D->>J: python -m scripts.index_knowledge_base
    J->>L: load and split all Markdown
    L-->>J: chunks
    J->>K: index_chunks(all_chunks)
    K->>V: get_vector_resources
    K->>Q: create/validate collection and scroll existing
    K->>K: compare IDs, hashes and model names
    K->>V: encode changed texts
    K->>Q: upsert changed, delete stale
    K-->>D: total, embedded, unchanged, deleted
```

## Search and alternatives

[search_documents](../../app/ai/indexing/knowledge_index.py) reads only the knowledge collection and model-name-matching points, embeds query, returns full payload plus float score. Product index search restricts to SQL-approved IDs and model and returns only IDs/scores. Both use shared normalized embeddings.

Current Markdown heading chunking avoids cutting short policy sections. Token/recursive splitting, overlap, semantic chunking or parent-child retrieval may help long heterogeneous documents. Current parser discards preamble before first ##, does not read PDFs/OCR or cap section token length. Add these only if actual data requires them.

A full-scan local Qdrant prototype is fine for small catalogs. Server-scale search may use HNSW approximate nearest neighbor; don't claim production ANN usage from this local test. HNSW navigation trades recall for speed; IVF clusters vectors, PQ compresses them; alternatives include pgvector or FAISS. HNSW settings and benchmark are not configured here.

## Updating and troubleshooting

- `python -m scripts.reindex_products` repairs missing/stale products.
- `python -m app.ai.ingestion` previews policy chunks.
- `python -m scripts.index_knowledge_base` reconciles policy points.
- Stop all API processes sharing local QDRANT_PATH first. Do not point product and knowledge to the same collection. For model changes reindex both; for incompatible dimension use new collections rather than deleting old data blindly.
- `python -m pytest tests/test_semantic_search.py tests/test_document_retrieval.py tests/test_ai_architecture.py -q` checks incremental indexing, model filtering and shared resources.
