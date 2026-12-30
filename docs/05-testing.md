# 5. Testing and evaluation

[Back to project](../README.md)

A unit test checks whether our code behaves as expected. Evaluation checks how well the search and AI answers work on example questions. Both are needed.

## Run automated tests

```powershell
python -m pytest -q
```

The tests use in-memory SQLite and Qdrant, fake embeddings and mocked LLMs. [tests/conftest.py](../tests/conftest.py) replaces real database and model dependencies for testing. No actual Ollama generation is required.

| Test | What it checks |
| --- | --- |
| [test_auth.py](../tests/test_auth.py) | Login, registration and permissions |
| [test_catalog_cart.py](../tests/test_catalog_cart.py) | Catalog, stock, checkout, key reuse and cancellation |
| [test_semantic_search.py](../tests/test_semantic_search.py) | Product index changes, filters and search |
| [test_retrieval.py](../tests/test_retrieval.py) | BM25, RRF and metrics |
| [test_ai_architecture.py](../tests/test_ai_architecture.py) | Shared resources, shutdown and factory objects |
| [test_document_retrieval.py](../tests/test_document_retrieval.py) | Chunk updates, strategies, groups and fallback |
| [test_advanced_document_rag.py](../tests/test_advanced_document_rag.py) | HyDE, correction, verification, citations and metrics |

Passing tests do not prove the real LLM gives good answers, that all migrations work or that the project can handle production concurrency.

## Evaluate product search

[search_eval_data.json](../evaluation/search_eval_data.json) stores questions, filters and expected relevant product IDs. This expected answer data is **ground truth**. It is not another catalog.

```mermaid
flowchart LR
    Q["Same labeled questions"] --> A["Semantic"]
    Q --> B["BM25"]
    Q --> C["Hybrid"]
    Q --> D["Reranked"]
    A --> M["Compare with ground truth"]
    B --> M
    C --> M
    D --> M
    M --> R["Metric report"]
```

[evaluate_search.py](../evaluation/evaluate_search.py) runs against the API. Ensure labeled product IDs match the seeded SQL database. BM25 ranking is reconstructed from the hybrid endpoint (not a separate BM25 API); missing or truncated lexical ranks limit the comparison.

```powershell
python -m evaluation.evaluate_search
```

Suppose 3 products are relevant overall. Search returns 5 results, with 2 relevant products. The first relevant one is at rank 2.

| Metric | Meaning | Example |
| --- | --- | --- |
| Precision@5 | Relevant returned out of 5 slots | 2/5 |
| Recall@5 | Relevant found out of all 3 relevant | 2/3 |
| RR / MRR | 1 divided by first relevant rank; average for MRR | 1/2 |
| Hit Rate | Did we find any relevant result? | 1 |
| NDCG | Are more relevant items near the top? | Higher is better |

[metrics.py](../evaluation/metrics.py) implements these using Python. The earlier four-question experiment gave all methods Precision@5=0.30 and Recall/MRR/Hit/NDCG=1.00. This does not prove hybrid or reranking improves quality. Use more varied cases, compare the same data and hold some cases out for testing.

## Evaluate document RAG

[document_rag_eval_data.json](../evaluation/document_rag_eval_data.json) has 18 manually labeled questions. Labels include expected sections, answer and answerability (full, partial or none). Include paraphrases, multiple requirements, unknown policies and prompt injection.

[document_rag_metrics.py](../evaluation/document_rag_metrics.py) uses source-set comparisons and claim-level judge results, not RAGAS. [evaluate_document_rag.py](../evaluation/evaluate_document_rag.py) calls the actual document RAG API and can use an LLM judge.

Example: the answer uses 3 sections, only 2 sections are required, and 1 overlaps. Context precision = 1/3, context recall = 1/2.

| Metric | What it asks |
| --- | --- |
| Context precision | What fraction of returned unique sections are relevant? |
| Context recall | What fraction of required sections were found? |
| Faithfulness | What fraction of factual claims are supported by actual evidence? |
| Correctness | Is it correct compared with the expected answer? |
| Answer relevance | Does it answer the question? |
| Completeness | Does it cover the needed information? |
| Citation correctness | Do cited claims have supporting citations? |
| Citation completeness | How many factual claims have supporting citations? |
| Appropriate abstention | Does it say what is unknown rather than invent? |

Faithfulness checks retrieved evidence, not the reference answer. Correctness uses the ground truth. A wrong answer can be faithful to a wrong source, so these are separate checks.

For a no-answer case there are no required sources, so source precision/recall are N/A. Other zero-denominator metrics also report N/A. The report shows counts, failures and means over evaluated cases. The endpoint latency excludes the offline judge. Judge output is an estimate; manually review failures.

Run the API with indexed policies first. In a separate PowerShell session:

```powershell
$env:ECOMMERCE_EVAL_TOKEN = "<your valid dev access token>"
python -m evaluation.evaluate_document_rag --label baseline --output document_rag_report_baseline.json
# For just source metrics and API latency:
python -m evaluation.evaluate_document_rag --retrieval-only --label baseline-retrieval
Remove-Item Env:ECOMMERCE_EVAL_TOKEN
```

The label describes settings, but does not change them. The current defaults enable document reranking, evidence correction and answer verification. To compare with Advanced RAG, first start the API with direct retrieval and these three switches set to false for a basic RAG baseline. Restart the API with a different mode or judge flags, then repeat with the same dataset/models and a different report name. The default HTTP timeout is 600 seconds for endpoint requests. Choose a different offline judge using --judge-model. Access tokens can expire during slow runs; inspect errors and get a new test token. Reports named document_rag_report*.json are ignored by Git.

Runtime guardrails reject or revise individual answers. Offline evaluation measures the whole system on labeled data. The benchmark answers must not be indexed as knowledge or supplied to the runtime answer generator.

## Debug common problems

| Problem | Check |
| --- | --- |
| 401 or 403 | Expired access token or missing permission |
| 422 | Wrong input, missing field or header |
| 409 during checkout | Reused key with different input or concurrent request |
| 503 AI error | Read server traceback; check Ollama, model, index and schema |
| ReadTimeout | Ollama inference time; OLLAMA_TIMEOUT_SECONDS defaults to 300 |
| Qdrant locked | Stop other processes using the same local directory |
| Wrong price or stock | SQL filters, not vector score |
| Missing product | Reindex and check eligible IDs, model and filters |
| Missing policy section | Check retrieval.search_queries and diagnostics.correction_queries |
| Wrong claim with citation | Citation validity is not faithfulness; inspect source and verifier |
| Slow first request | Model download or initial loading |

Do not share real tokens or private data from logs.

## What to learn next

We have a backend and Advanced RAG workflow. First run real-model evaluations, including unsupported questions, compare retrieval strategies and tune any thresholds using labels. Then we will build agents using typed tools, a bounded loop, state and memory, backend permission checks, confirmation before purchases, tracing and evaluation. LangGraph, MCP and multi-agent designs come later.

Production work also includes real provider integrations, durable events, safer concurrency and deployment security. Do not call the current prototype production-ready.
