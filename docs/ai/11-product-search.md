# 11. Product search: SQL, dense, BM25, hybrid and reranking

[Guide index](../README.md)

Read [product retrieval](../../app/ai/retrieval/products/) and [ranking](../../app/ai/ranking/). The search routes in [catalog/router.py](../../app/catalog/router.py) are public read-only GETs. All construct SemanticSearchRequest and inject CatalogService. Schema validates query, limits, nonnegative finite price range and semantic score threshold.

## Responsibilities

| Module | Symbol | What returns |
| --- | --- | --- |
| semantic.py | SemanticSearchService.search | SemanticSearchHit (live product + cosine score) |
| keyword.py | tokenize, keyword_search | ordered product IDs |
| hybrid.py | HybridSearchService.search | HybridSearchHit (product, ranks, RRF score) |
| reranked.py | RerankedSearchService.search/rerank | RerankedSearchHit (hybrid fields + reranker score/rank) |
| ranking/fusion.py | reciprocal_rank_fusion | ranked ID/score pairs |
| ranking/reranker.py | get_reranker_model | cached CrossEncoder instance |

```mermaid
flowchart TD
    Q[Query and explicit filters] --> SQL[CatalogService.list_products via SQL]
    SQL --> Eligible[by_id: available product entities]
    Eligible --> Dense[MiniLM query + Qdrant allowed IDs]
    Eligible --> BM[Tokenize catalog and query + BM25]
    Dense --> RRF[Reciprocal rank fusion]
    BM --> RRF
    RRF -->|hybrid endpoint| Result[Map IDs to current ProductOut]
    RRF -->|reranked endpoint| Rerank[Cross-encoder query/product pairs]
    Rerank --> Result
    Dense -->|semantic endpoint only| Result
```

## Semantic search

```mermaid
sequenceDiagram
    actor U as Client
    participant R as Catalog router
    participant S as SemanticSearchService
    participant C as CatalogService
    participant I as QdrantSemanticIndex
    participant Q as QdrantClient
    U->>R: GET /catalog/semantic-search?q=laptop&max_price=80000
    R->>S: construct(CatalogService), search(request)
    S->>C: list_products(filters, limit=None)
    C-->>S: eligible ProductEntity list
    S->>S: by_id (exclude unavailable)
    S->>I: search(query, allowed IDs, limit, min_score) in threadpool
    I->>I: encode query via shared model
    I->>Q: query_points (allowed IDs and model)
    Q-->>I: point IDs and cosine scores
    I-->>S: list of (ID, score)
    S->>S: map to SQL product fields
    S-->>U: SemanticSearchHit list
```

No LLM call. If no eligible rows, returns [] without opening model. Product index does not decide prices. Cosine direction similarity (normalized vectors) can find related wording beyond exact tokens, but can rank a general laptop above a GPU model. Scores are not probabilities.

## BM25 flow

`keyword_search(query, products, limit)` receives the already SQL-filtered list. It creates one string per product (name, brand, description, attributes), regex tokenizes to lowercase ASCII alphanumeric words, builds BM25Okapi(corpus), tokenizes query, computes scores via get_scores, filters candidates with shared tokens, sorts by score and returns IDs. It does not create Qdrant vectors or use the LLM.

BM25 uses term frequency saturation, inverse document frequency (rare terms often matter more) and length normalization. Exact model name "RTX 4050" can benefit. Corpus is rebuilt for each request, so term frequencies/IDF describe that eligible subset. No standalone BM25 HTTP endpoint; evaluator reconstructs rank from hybrid response. Production options include inverted-index search (OpenSearch/Elasticsearch) or Qdrant sparse vectors.

## Hybrid and RRF

`HybridSearchService(catalog).search(request)` obtains eligible by_id, chooses candidate_limit=min(len(by_id), max(20, limit*4)), retrieves dense and keyword lists (sequential calls inside threadpool), uses reciprocal_rank_fusion([keyword_ranking, semantic_ranking]) and maps top IDs back to SQL entities. Dense search here does not propagate min_score; that feature is exposed through semantic endpoint.

```mermaid
sequenceDiagram
    participant S as HybridSearchService
    participant C as CatalogService
    participant I as Product index
    participant K as keyword_search
    participant F as reciprocal_rank_fusion
    S->>C: list_products(explicit filters, limit=None)
    C-->>S: eligible products
    S->>I: search(query, allowed IDs, candidate_limit)
    I-->>S: semantic ranking
    S->>K: keyword_search(query, products, candidate_limit)
    K-->>S: keyword ranking
    S->>F: fuse rankings
    F-->>S: sorted (ID, RRF score)
    S->>S: build semantic_rank / keyword_rank maps
    S-->>S: return top HybridSearchHit with live data
```

RRF combines **positions**, not unlike BM25 and cosine scores. Add 1/(60+rank) for each list containing an ID. Rank begins at 1; missing ID gives no contribution. Example:

| Product | Dense rank | BM25 rank | RRF |
| --- | --- | --- | --- |
| HP Victus | 1 | 1 | 0.032787 |
| Dell Inspiron | 3 | 2 | 0.032002 |
| Lenovo IdeaPad | 2 | 3 | 0.032002 |

Tie scores use stable ordering; they do not establish relevance. Top-k candidate pool is intentionally larger than final limit, bounded by catalog size. Weighted normalized scoring or learned ranking are alternatives but require calibration or training.

## Cross-encoder reranking

RerankedSearchService constructor creates HybridSearchService(catalog). search clones request with candidate_limit=min(50,max(20,limit*4)), awaits hybrid search, returns [] when no products, else passes candidates to rerank in threadpool.

```mermaid
sequenceDiagram
    participant S as RerankedSearchService
    participant H as HybridSearchService
    participant M as get_reranker_model
    participant X as CrossEncoder
    S->>H: search(candidate_request)
    H-->>S: hybrid top candidate pool
    S->>M: get_reranker_model()
    M-->>S: cached CrossEncoder instance
    S->>X: predict([(query, product text), ...], batch_size=8)
    X-->>S: scores
    S->>S: sort descending, slice original limit
    S-->>S: RerankedSearchHit plus prior hybrid rank
```

Product text includes name, description, brand, specifications. Query-candidate pair scores can be negative unbounded logits; higher is better for that ranking, not a calibrated probability. Doesn't rank all catalog items or recover items absent from the hybrid pool. No hard budget calculation by reranker; SQL handles it first. No relevance cutoff by default, so irrelevant products can appear when top-k exceeds relevant set.

Tests: [test_retrieval.py](../../tests/test_retrieval.py), [test_semantic_search.py](../../tests/test_semantic_search.py), and [evaluation](../16-testing-evaluation.md). Tune candidate pool, model and relevance cutoffs based on labeled cases, latency and recall.
