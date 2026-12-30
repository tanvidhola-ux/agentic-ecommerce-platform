# 16. Testing, experiments and evaluation

[Guide index](README.md)

## Automated tests

Use `python -m pytest -q` from the repository root. [tests/conftest.py](../tests/conftest.py) uses SQLite in-memory StaticPool, creates/drops ORM tables per test, overrides get_db_session and (for selected fixtures) get_current_user. httpx ASGITransport calls FastAPI without starting an HTTP server. An autouse fixture creates in-memory Qdrant and injects three-dimensional FakeEmbeddingModel; it closes client. No actual model download or Ollama generation is required for these tests.

```mermaid
flowchart LR
    Tests[pytest] --> Client[httpx AsyncClient + ASGITransport]
    Client --> API[FastAPI]
    API --> Override[dependency overrides]
    Override --> DB[(In-memory SQLite)]
    API --> AI[AI services]
    AI --> Fake[Fake embedding or injected LLM]
    AI --> Q[(In-memory Qdrant)]
```

| Test file | Main properties |
| --- | --- |
| [test_auth.py](../tests/test_auth.py) | registration, duplicate email, login, disabled user |
| [test_catalog_cart.py](../tests/test_catalog_cart.py) | catalog CRUD/filtering/events, admin, claims/replay, state and cancellation |
| [test_semantic_search.py](../tests/test_semantic_search.py) | stable semantic text, live SQL filter, events, deletion/reconciliation, min_score, invalid search, 503 |
| [test_retrieval.py](../tests/test_retrieval.py) | tokenization, BM25, RRF, metrics |
| [test_document_retrieval.py](../tests/test_document_retrieval.py) | planner, independent groups, original retained, fallback, no uncalibrated threshold, expansion failures, trace, incremental chunks |
| [test_ai_architecture.py](../tests/test_ai_architecture.py) | shared resources, factory instantiation, injected strategy, optional product reranking, chunk IDs |

These tests verify control flow and local integration, **not actual embedding relevance, LLM faithfulness, provider reliability or production concurrency**. Also test real migrations separately and real providers in an isolated environment if implemented.

## Product retrieval evaluation

[search_eval_data.json](../evaluation/search_eval_data.json) stores question, filter objects and manually assigned relevant product IDs with graded relevance. It is separate from SQL because it is ground truth (expected answers), not a second product catalog. Pin the catalog snapshot and verify IDs match before benchmarking. Run against a seeded/reconciled API:
```powershell
python -m evaluation.evaluate_search
```
[evaluate_search.py](../evaluation/evaluate_search.py) calls semantic, hybrid and reranked APIs and reconstructs BM25 ranks from hybrid's keyword_rank field (request limit 50, checks for gaps/truncation; not a dedicated lexical endpoint). It calculates averages at K=5.

```mermaid
flowchart TD
    Labels[Labeled query + filters + relevance grades] --> Run[Same queries per method]
    Run --> Dense[Semantic]
    Run --> Lex[BM25 reconstructed]
    Run --> Hybrid[Hybrid]
    Run --> Rank[Reranked]
    Dense --> Met[Compare IDs and grades]
    Lex --> Met
    Hybrid --> Met
    Rank --> Met
    Labels --> Met
    Met --> Report[Per query + macro-average metrics]
```

[metrics.py](../evaluation/metrics.py):

| Metric | Question answered |
| --- | --- |
| Precision@K | How many of K slots contain relevant results? denominator K even when fewer are returned |
| Recall@K | What fraction of known relevant products were found? |
| RR@K / MRR@K | Reciprocal rank of first relevant result / average over queries |
| Hit@K | Does any relevant result appear? |
| NDCG@K | Do higher graded relevant results rank earlier relative to ideal ranking? |

Example: 5 returned slots, only 2 of the 3 relevant products found -> precision 2/5, recall 2/3. If first relevant is rank 2, RR=1/2, Hit=1; NDCG also reflects grades. Functions assume unique returned IDs. Queries with no relevant ground-truth IDs yield recall/NDCG zero by implementation; track no-answer queries separately.

The earlier four-query experiment found all four methods Precision@5=0.30, Recall/MRR/Hit/NDCG=1.00. This small dataset has ceiling effects; it does not prove hybrid or reranking improves retrieval. Evaluator BM25 reconstruction is reliable only when the needed lexical ranks survive the hybrid output. A fair larger benchmark should retrieve lexical results directly, include ambiguous wording, exact specs, multiple intents, no matches, hard filters (measure violations), graded relevance and latency/cost. Split tuning and held-out cases.

## Document retrieval and generation evaluation (future work)

Use a separate labeled dataset with question, expected evidence chunk/file+section, answerable flag and expected material facts. Include multi-requirement, paraphrase, unsupported policy and malicious instruction-in-document cases.

- Retrieval metrics: chunk recall, coverage of independent requirements, MRR/NDCG where relevance grades exist; record effective strategy, search counts and latency.
- Generation metrics: evidence faithfulness, completeness, answer relevance, citation validity/support, correct abstention. Use manual review or evaluated judges, not only exact answer string.
- Compare direct, decomposition, MQ, reranker off/on on identical corpus; HyDE when integrated. Tune fallback threshold on calibration data and test held out. Track token usage/LLM calls. No validated improvement claim until measured.

## Debug recipe

| Symptom | Inspect |
| --- | --- |
| 503 from /ai/rag | API traceback, Ollama running/model available, query schema, catalog/index initialization |
| 503 from /ai/document-rag | knowledge indexed, Qdrant directory ownership, LLM timeout/validation, collection/model match |
| ReadTimeout from Ollama | local inference/model load, 60s adapter timeout vs smoke script 300s, resource pressure; consider bounded configurable timeout |
| Qdrant local storage lock | stop API before running scripts; one local process, separate server for multiple workers |
| Slow first request | model lazy loading/HF download, reranker first-use, Ollama cold start |
| Price/stock mismatch | catalog filters and SQL product data, not vector payload |
| Missing document requirement | inspect retrieval.trace.search_queries, group candidates, decomposition and rerank per group |
| Repeated/uncited fact | inspect actual source content and generation prompt; citation presence is not faithfulness |
| Embedding changed dimension | use appropriate new collections and reindex both |
| Logging or security | redact secrets/tokens, addresses and private order data from logs; do not circulate full real curl headers |

Use [config](01-setup.md) for local settings. The docs describe behavior, not substitutes for tests.
