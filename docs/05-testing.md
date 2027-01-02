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
python -m evaluation.evaluate_document_rag --login --label baseline --output document_rag_report_baseline.json
# For just source metrics and API latency:
python -m evaluation.evaluate_document_rag --login --retrieval-only --label baseline-retrieval
```

With --login, enter a local development account when prompted. The script keeps the refresh cookie, refreshes an expired access token, retries that question once, and logs out its session after the run. It does not save credentials in reports. Use HTTPS if running against a remote API. For short runs you can still set ECOMMERCE_EVAL_TOKEN and omit --login.

The label describes settings, but does not change them. The current defaults enable document reranking, evidence correction and answer verification. To compare with Advanced RAG, first start the API with direct retrieval and these three switches set to false for a basic RAG baseline. Restart the API with a different mode or judge flags, then repeat with the same dataset/models and a different report name. The default HTTP timeout is 600 seconds for endpoint requests. Choose a different offline judge using --judge-model. Access tokens can expire during slow runs; --login handles refresh automatically. Endpoint latency excludes login, token refresh and the failed authentication request. Reports named document_rag_report*.json are ignored by Git.

Runtime guardrails reject or revise individual answers. Offline evaluation measures the whole system on labeled data. The benchmark answers must not be indexed as knowledge or supplied to the runtime answer generator.

## Test the evidence evaluator alone

[evidence_eval_data.json](../evaluation/evidence_eval_data.json) has 15 manually labeled questions with fixed excerpts: 5 sufficient, 5 partial and 5 insufficient. The expected status and reason are used only for evaluation, not sent to the judge. The excerpts are fixed policy snapshots; review their labels if the policies change.

With Ollama running, first test the packaging case, then run the full benchmark:

```powershell
python -m evaluation.evaluate_evidence --case packaging --output evidence_eval_report_packaging.json
python -m evaluation.evaluate_evidence --output evidence_eval_report_baseline.json
```

This calls the existing EvidenceEvaluator directly; no FastAPI server, authentication, embeddings or Qdrant are required. Use --model to compare an installed judge model. Keep the same labeled cases when comparing models or prompts.

The report shows expected and predicted labels, missing queries, per-class precision/recall/F1, and a confusion matrix (rows are actual labels, columns are predictions). Class scores and accuracy use completed judgments; failed model calls are reported separately, and correct_fraction_of_all_cases counts them as not correct. Review incorrect predictions and unnecessary correction queries before changing prompts. If we use these examples to guide a prompt change, treat the repeated benchmark as a development comparison; use additional unseen questions before claiming the prompt generalizes.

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

The agent now uses LangChain create_agent, native tools and LangGraph persistent approval for cart and order actions. Run real-model evaluations and compare retrieval strategies on the same labeled data. MCP and multi-agent designs remain future work.

Production work also includes real provider integrations, durable events, safer concurrency and deployment security. Do not call the current prototype production-ready.


## Shared search regression checks

```powershell
python -m pytest tests/test_attribute_filters.py tests/test_agent.py tests/test_ai_architecture.py tests/test_semantic_search.py -q
```

These check that RAG and the agent use exactly the same JSON schema, apply the same hard filters, and use the same reranker setting. They also check missing price filters, limits from 1 to 50, larger requested result counts, public search endpoints and Qdrant collection configuration. They use simulated LLM responses and an in-memory database/index. Run Swagger with your actual Ollama model to check tool choice and extraction accuracy.


## Agent evaluation

Unit tests check our code with fake LLM responses. This benchmark calls the
real agent endpoint, without a second LLM judge.

```powershell
python -m evaluation.evaluate_agent --login --case mixed
python -m evaluation.evaluate_agent --login --label qwen --output agent_eval_report_qwen.json
```

Use the seeded demo catalog and current policy documents. The stock case uses
product ID 5 from the demo database; change that case if IDs differ. Live price
and stock answers should match the actual tool data, not an old seed value.
The label describes your server settings; it does not change the model.
The script refreshes the access token as needed, just like the RAG benchmark.

The file evaluation/agent_eval_data.json has 11 labeled questions. Each case
lists the expected tools and, where applicable, arguments, execution order,
policy citations and an expected answer. A report contains the actual
arguments, results, answer, outcome and endpoint latency.

| Metric | Meaning |
| --- | --- |
| tool_selection | All required tool names attempted, no unexpected names |
| required_tool_recall | Fraction of required tools that succeeded |
| tool_success_rate | Successful calls divided by all attempted calls |
| argument_accuracy | Fraction of labeled tool argument sets matched by a successful call |
| sequence_correctness | Required successful tool calls appeared in order |
| stock_id_from_search | A successful stock call used an ID from an earlier product search |
| citation_guard_pass | Recognized citations were valid; a blocked answer counts as 0 |
| expected_citation_coverage | Fraction of expected source IDs cited and actually retrieved |
| answered_outcome | Agent returned a normal answer, not a limit or citation failure |

Null means the check does not apply (for example, tool success rate for a
greeting). Averages exclude null; the report shows the evaluated count.
Endpoint errors are counted separately. Successful HTTP responses are not
necessarily correct answers. Arguments are compared against labeled hard
constraints only; extra filters, search relevance and answer quality still
need review.

Compare models under the same dataset, catalog, policy documents and retrieval
settings. Read each answer alongside its trace and expected answer. Check
faithfulness, completeness, irrelevant details and false claims of actions
manually; those are not automatically graded here. The report leaves
manual_review empty for you to fill. Keep local reports private and do not
commit them. There are no additional judge calls.


## Conversation memory tests

```powershell
python -m pytest tests/test_conversation_memory.py -q
```

These tests cover follow-up context, fresh conversations, the sliding window,
stored history, pagination, invalid IDs, ownership, deletion, a failed
model call, citation-blocked replies, overlapping conversation claims, legacy history migration and checkpoint persistence after reopening.
The LLM responses are simulated. To check actual model understanding, send a
product request followed by a question using "it" and the same conversation ID
in Swagger; inspect the answer and tool calls.


## Long-term memory tests

```powershell
python -m pytest tests/test_semantic_memory.py -q
```

These tests check save, update, semantic search, deletion, user isolation and
argument validation using real SQLite Store tables, fake embeddings and fake LLM
responses. They also test reopening the AI database, deleting vectors, and importing legacy Qdrant preferences without restoring forgotten entries.
They do not measure the actual model's tool selection accuracy.

Use the examples in [Agent](06-agent.md#long-term-semantic-memory) to test
the real model. Inspect the tool trace and the stored memory using
GET /api/v1/ai/memories rather than relying on the final answer alone.


## Approval tests

Run `python -m pytest tests/test_graph_approval.py -q`. Tests use a scripted
LLM but real graph execution, order services and a test database. They cover
rejection, wrong owner, reused approval, changed cart, two sequential approvals in one turn, real checkout and
cancellation in the simulated store, and reopening a SQLite checkpoint file.
The benchmark never approves a cart or order mutation. Its approval_proposed metric checks the requested action and arguments separately from executed-tool success; a pending action is not a successful write. Use a disposable dev
account because automatic memory tools may still save preferences.
