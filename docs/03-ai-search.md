# 3. AI search and indexing

[Back to project](../README.md) | [Next: RAG](04-rag.md)

## Three models, three jobs

| Model | Input and output | Purpose |
| --- | --- | --- |
| all-MiniLM-L6-v2 (SentenceTransformer) | Text to a 384-dimensional vector | Find similar product or document text |
| ms-marco-MiniLM-L6-v2 (CrossEncoder) | Question and candidate together to one score | Rerank candidates |
| Qwen2.5:7b (Ollama) | Messages to generated text or JSON | Understand questions and write answers |

An **embedding** is a vector that represents text meaning. Query and document vectors are encoded separately (bi-encoder). Similar wording can have different tokens but nearby vectors. A cross-encoder reads the pair together and scores how well the text answers the question. It is slower per candidate, so we use it after search. The generator writes an answer; it does not know our live catalog automatically.

These are pretrained models. We do not train them in this app.

## Shared objects: index, model and client

Read [indexing](../app/ai/indexing/), especially vector_store.py, product_index.py, embeddings.py and knowledge_index.py.

```mermaid
classDiagram
    class VectorResources {
        +model
        +client
        +model_name
        +lock
    }
    class QdrantSemanticIndex {
        +resources
        +collection
        +upsert(products)
        +search(query, allowed_ids, limit)
        +reconcile(products)
        +delete(product_id)
    }
    QdrantSemanticIndex --> VectorResources : uses
    VectorResources --> SentenceTransformer : owns model
    VectorResources --> QdrantClient : owns client
```

- QdrantSemanticIndex is our Python wrapper around product search/index operations. It is not the model or the vector database.
- VectorResources holds a model, QdrantClient and lock. It is reused by product and document indexing.
- QdrantClient sends vector read/write requests. Product and policy points are in different collections.
- get_index() returns the cached product index. get_vector_resources() creates shared resources on the first call.

```mermaid
sequenceDiagram
    participant P as Product search
    participant I as get_index
    participant V as get_vector_resources
    participant M as SentenceTransformer
    participant Q as QdrantClient
    P->>I: get_index
    I->>V: Get shared resources
    V->>M: Load model on first call
    V->>Q: Open client on first call
    V-->>I: VectorResources
    I-->>P: QdrantSemanticIndex
    participant D as Document search
    D->>V: Get shared resources
    V-->>D: Same model and client
```

Every new query still needs an embedding. We avoid loading model weights again and again. This is called lazy loading and caching. The reranker has its own cached model, returned by get_reranker_model(). The functions in knowledge_index.py also use get_vector_resources(). A separate process (including a new script run) has its own cache. The resource lock protects shared vector operations. Local disk Qdrant cannot be opened by multiple processes at the same time. When the API stops, its FastAPI lifespan calls close_indexes(). This clears the cached product index and closes the shared Qdrant client. Both indexing scripts also close it before exiting. No model is loaded just to shut down.

## Product indexing: what happens when the product changes?

Read [product_index.py](../app/ai/indexing/product_index.py) and [subscribers.py](../app/ai/indexing/subscribers.py).

One product is one vector point. The point ID equals SQL product.id. product_text builds a string from name, brand, description and sorted attributes. Price and stock are excluded because SQL handles them live.

```mermaid
flowchart TD
    E["Product saved or reindex script"] --> T["Build product text"]
    T --> H["Calculate SHA-256 text hash"]
    H --> C{"Hash or model name changed?"}
    C -->|Yes| M["model.encode changed texts"]
    M --> Q["Upsert point with same product ID"]
    C -->|No| K["Keep existing vector"]
    D["Product deleted"] --> R["Delete point by product ID"]
```

Example: an HP laptop's name changes, so the hash changes and it is embedded again. A price-only update produces the same hash; embedding is skipped. An event subscriber calls upsert after catalog writes. The hash comparison happens inside the index, not in the event bus.

Reconcile (scripts/reindex_products.py) compares current SQL products with stored point IDs and deletes points for missing products. It also embeds new/changed entries. Upsert returns the number embedded; reconcile reports the total current products. Checkout changes stock in SQL directly, which search checks live.

If the model changes, embeddings must be rebuilt. Incompatible vector dimensions need a new collection. Do not delete old data blindly.

## Document indexing: from Markdown to vectors

Read [app/ai/ingestion](../app/ai/ingestion/), [knowledge_index.py](../app/ai/indexing/knowledge_index.py) and [scripts/index_knowledge_base.py](../scripts/index_knowledge_base.py).

Our policy documents are short Markdown files. We split on ## headings.

```markdown
# Return and Refund Policy
## Return Eligibility
Electronics can be returned within 7 days of delivery.
## Packaging Requirements
Returned products must include their original packaging.
```

This creates two chunks, each with chunk_id, source, section and text. A chunk is a piece of a document.

```json
{"chunk_id":"return_policy.md:1","source":"return_policy.md","section":"Return Eligibility","text":"Electronics can be returned within 7 days of delivery."}
```

```mermaid
flowchart TD
    A["Markdown file"] --> B["load_document"]
    B --> C["chunk_document by heading"]
    C --> D["index_chunks"]
    D --> H["Get stable UUID5 from chunk_id"]
    D --> J["Hash section plus text"]
    H --> T{"New or changed?"}
    J --> T
    T -->|Yes| M["Encode heading and text"]
    M --> Q[("Knowledge collection")]
    T -->|No| S["Keep vector"]
    D --> X["Remove deleted chunk IDs"]
    X --> Q
```

Heading and body are embedded together. Qdrant keeps the actual excerpt and source metadata for citation. UUID5 gives the same point ID for the same logical chunk, so upsert replaces it instead of creating duplicates. Changed content or model name triggers embedding. Reordering headings can change position-based IDs.

Unlike product events, editing a Markdown file does not automatically trigger indexing. Run the script again. Empty input is rejected to avoid accidental deletion of the entire index.

```powershell
# Stop the API first when using local Qdrant.
python -m scripts.reindex_products
python -m app.ai.ingestion
python -m scripts.index_knowledge_base
```

Why heading splitting? A policy heading keeps one short topic together. Fixed-size, recursive, overlap and semantic chunking are useful for longer text; OCR is needed for scanned documents. Our current splitter does not parse PDFs or cap section length.

## Product search: the four techniques

Read [app/ai/retrieval/products](../app/ai/retrieval/products/) and [app/ai/ranking](../app/ai/ranking/).

```mermaid
flowchart TD
    Q["Query and filters"] --> S["CatalogService.list_products"]
    S --> A["SQL approved product IDs"]
    A --> D["Semantic search with Qdrant"]
    A --> K["BM25 keyword search"]
    D --> F["RRF combines ranks"]
    K --> F
    F --> H["Hybrid results"]
    H --> R["Optional CrossEncoder rerank"]
    R --> O["Return top products with live SQL fields"]
    D -->|Semantic endpoint| O
    H -->|Hybrid endpoint| O
```

### 1. Semantic search

Example: "laptop for coding" may retrieve a product with description "everyday productivity".

SemanticSearchService and HybridSearchService call eligible_products in retrieval/products/common.py, which fetches eligible products through CatalogService. QdrantSemanticIndex.search embeds the query and calls Qdrant with allowed product IDs and embedding model filter. The blocking operation runs in a worker thread. It returns IDs and cosine similarity scores. The service maps IDs back to live SQL details. There is no generative LLM call. If no eligible rows, it returns an empty list.

Cosine compares vector direction. Higher scores mean more similar for that search, not a probability. A min_score filter is available on the semantic endpoint.

### 2. Keyword search (BM25)

Example: "RTX 4050" should favor a product containing those exact words.

keyword_search in keyword.py:
1. Build one text string per eligible product.
2. Tokenize by lowercase alphanumeric words.
3. Create BM25Okapi using the tokenized corpus.
4. Tokenize query and call get_scores.
5. Keep products sharing query tokens, sort by score and return IDs.

BM25 rewards matching terms, gives rare terms more importance, limits the reward for repeated words and accounts for document length. The corpus is rebuilt for the eligible products on each request.

### 3. Hybrid search and RRF

HybridSearchService runs both searches, then reciprocal_rank_fusion combines their rankings using product IDs.

Do not add cosine and BM25 scores: they measure different things. RRF uses rank positions. For each ranking containing a product, add 1 / (60 + rank). Rank starts at 1.

| Product | Semantic rank | BM25 rank | RRF score |
| --- | ---: | ---: | ---: |
| HP Victus | 1 | 1 | 0.032787 |
| Dell Inspiron | 3 | 2 | 0.032002 |
| Lenovo IdeaPad | 2 | 3 | 0.032002 |

Both Product RAG and agent search use get_product_retriever(catalog) in retrieval/products/factory.py. With PRODUCT_RAG_USE_RERANKER=false they use hybrid search; true adds reranking. The separate catalog search endpoints still select their requested algorithms directly.

We retrieve a bigger candidate set before returning the final top products: min(number eligible, max(20, limit * 4)). Missing products in one ranking receive no contribution from that list. The score is not a probability.

### 4. Reranking

RerankedSearchService first calls HybridSearchService. It asks for min(50, max(20, limit * 4)) results, then calls get_reranker_model() to obtain the shared CrossEncoder. predict receives question/product-text pairs, returns scores, and the service sorts and takes the requested limit.

It does not search the whole catalog again. It cannot recover a missing candidate. Its scores can be negative; higher is better for that query.

### Why Qdrant?

Qdrant stores vectors and handles search, updates, deletion and filters. FAISS is a vector index library; pgvector can keep SQL and vectors in one database. We chose Qdrant for its point management and filtered search.

For small local catalogs, exact search is fine. At scale, ANN trades some recall for speed. HNSW moves through a graph of similar vectors; IVF searches selected clusters; PQ compresses vectors to save memory. We have not configured or benchmarked production ANN here.

**Test:** call semantic-search, hybrid-search and reranked-search with the same query and price filter. Compare IDs, ranks and latency using [evaluation](05-testing.md). Production alternatives include an inverted index or sparse vectors for keyword search and calibrated score fusion.

## Multi-attribute filters

A search can require several attributes at once (e.g. Size=M and Color=Navy).
In Swagger, the catalog, semantic, hybrid and reranked GET endpoints accept
an optional JSON object in the `attributes` query parameter:

```json
{"Size":"M","Color":"Navy"}
```

Use the usual query and price filters too. The original catalog
`attr_key` and `attr_value` pair remains supported as an extra AND condition.

Each requested attribute adds an SQL EXISTS predicate over the JSON column
(SQLite json_each, PostgreSQL json_each_text). All conditions must match.
String keys and string/numeric scalar values are compared case-insensitively
for common English catalog values; missing, null, nested and array values do
not match. Use catalog units and names (M rather than Medium, 16GB rather than
16 GB). The LLM is instructed to extract exact attributes, but that extraction
must still be evaluated.

SQL now applies attribute filters, sorting and pagination before returning
rows. AI retrieval gets all eligible candidates (limit=None) before ranking.
No migration or vector reindex is needed. These dynamic JSON predicates may
still scan rows; add measured database indexes or normalized attribute tables
for much larger catalogs.


## Shared search parameters

ProductSearchRequest (app/ai/schemas.py) is the one input model for Product RAG, the search_products tool and all three catalog search endpoints. It contains query, exact SQL filters, attributes and a limit from 1 to 50 (default 5). Reranking copies the same request with a larger candidate limit, then returns the original requested count at most. The cosine threshold min_score belongs only to direct semantic search, so the semantic endpoint passes it separately to SemanticSearchService.search.

The public catalog GET routes still use q in the URL. Their common get_search_request dependency parses the filters once. VectorResources.ensure_collection checks the embedding dimension and cosine distance for both Qdrant collections; their indexing and payloads remain separate.
