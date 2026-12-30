# 09. AI architecture and model lifecycle

[Guide index](../README.md)

## What each model does

| Model | Code | Input -> output | Lifetime |
| --- | --- | --- | --- |
| SentenceTransformer all-MiniLM-L6-v2 | indexing/embeddings.py | text -> normalized dense 384-dimensional vector (default model) | lazy shared per Python process |
| CrossEncoder ms-marco-MiniLM-L6-v2 | ranking/reranker.py | (query, candidate text) -> relevance score | separate lazy shared per process, optional |
| Qwen2.5:7b via Ollama | llm/client.py | message list -> generated string; optional schema for structured response | Ollama owns model weights; requests use adapter |

Retrieval similarity compares independently encoded query and document vectors (bi-encoder). Cross-encoder jointly reads pairs; more computation per candidate but potentially better ordering. Qwen generative model predicts tokens; it does not know live inventory or internal policy unless we supply them. None of these is trained or fine-tuned by this application.

```mermaid
flowchart TD
    HTTP[AI / Catalog routers] --> Product[ProductRAGService]
    HTTP --> Doc[DocumentRAGService]
    HTTP --> Plain[Standalone chat]
    HTTP --> PSearch[Product retrieval services]
    Product --> QP[Product query understanding]
    QP --> Client[OllamaClient]
    Product --> PSearch
    Doc --> Pipeline[DocumentRetrievalPipeline]
    Pipeline --> Planner[Selector and LLM planner / expansion]
    Planner --> Client
    Pipeline --> Backend[DocumentSearchBackend]
    PSearch --> PI[QdrantSemanticIndex]
    Backend --> KI[knowledge_index.search_documents]
    PI --> Shared[VectorResources]
    KI --> Shared
    Shared --> M[SentenceTransformer]
    Shared --> Q[(Qdrant collections)]
    PSearch --> Cross[CrossEncoder cache]
    Backend --> Cross
    Product --> Client
    Doc --> Client
    Plain --> Client
    Client --> Ollama[Ollama generation service]
```

## Files and responsibility

| Package | Purpose |
| --- | --- |
| [router.py](../../app/ai/router.py), [schemas.py](../../app/ai/schemas.py) | request and response Pydantic contracts, authenticated AI routes |
| [llm/](../../app/ai/llm/) | HTTP generation adapter and prompts |
| [indexing/](../../app/ai/indexing/) | shared resources, vector reads/writes, event subscribers |
| [ingestion/](../../app/ai/ingestion/) | Markdown loader and chunker |
| [query/](../../app/ai/query/) | product structured constraints, document planner and multi-query variations |
| [retrieval/products/](../../app/ai/retrieval/products/) | semantic, keyword, hybrid, reranked search |
| [retrieval/documents/](../../app/ai/retrieval/documents/) | strategy objects, selection, creation, shared backend, orchestration |
| [ranking/](../../app/ai/ranking/) | reusable RRF, cross-encoder |
| [rag/](../../app/ai/rag/) | product and document context construction, answer generation |

## Lazy resources: index vs model vs client

Read [vector_store.py](../../app/ai/indexing/vector_store.py), [embeddings.py](../../app/ai/indexing/embeddings.py), [product_index.py](../../app/ai/indexing/product_index.py).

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
      +ensure_collection()
      +upsert(products)
      +reconcile(products)
      +search(query, allowed_ids, limit)
      +delete(product_id)
    }
    QdrantSemanticIndex --> VectorResources : holds reference
    VectorResources --> SentenceTransformer
    VectorResources --> QdrantClient
    VectorResources --> RLock
```

An index in our code is a wrapper object providing domain-oriented indexing/search operations, not the embedding model or Qdrant collection itself. Qdrant also uses "index" to refer to its internal search structure; don't confuse these meanings.

```mermaid
sequenceDiagram
    participant X as First product search
    participant I as product_index.get_index
    participant V as vector_store.get_vector_resources
    participant R as VectorResources
    participant M as SentenceTransformer
    participant Q as QdrantClient
    X->>I: get_index()
    I->>V: get_vector_resources()
    V->>R: construct once under resource lock
    R->>M: load configured model
    R->>Q: open configured client
    V-->>I: cached resources
    I-->>X: cached QdrantSemanticIndex
    participant D as Later document search
    D->>V: get_vector_resources()
    V-->>D: same resources in this process
    Note over X,D: model.encode is performed for new queries; model weights are not reloaded
```

Lazy model loading avoids startup cost and model download during import. A reentrant lock protects shared encode/store operations and allows nested product reconcile -> upsert. Model and Qdrant client caches are not shared across processes. A CLI run starts its own process; separate script invocations can load weights again. Reranker has separate cache and first-use load; locks protect initialization, not all concurrent cross-encoder predictions. Local Qdrant disk directory cannot be opened by multiple clients concurrently across processes.

## Generative LLM adapter

[client.py](../../app/ai/llm/client.py) constructs payload of model, messages, stream=False, keep_alive="30m", temperature=0, optional format=schema; POSTs /api/chat using httpx.AsyncClient(timeout=60 in this snapshot). Returns message.content string; checks HTTP status and content type. It creates a new HTTP client per chat; Ollama may keep model in memory across requests. It does not maintain conversation history.

Structured query generation passes `Model.model_json_schema()` and validates `Model.model_validate_json(content)`. Schema constraints are not fact verification; extraction can still be semantically wrong. Temperature zero favors stability, not guaranteed determinism or truth.

Why separate adapter? To change hosting/model API with fewer changes to retrieval. Hosted LLM could avoid local GPU requirements but adds provider cost/privacy/network concerns; alternative local runtimes need compatibility with schema output. Reuse a shared HTTP client with lifecycle management if measuring connection overhead. Configuration changes require restart. Review server logs on HTTP 503, not expose raw prompts/tokens.

See [indexing](10-indexing.md), [product RAG](12-product-rag.md), [document RAG](14-document-rag.md).
