# Agentic E-commerce Platform

A FastAPI e-commerce backend with product search and Advanced RAG. Learn the backend first, then see how we use embeddings, Qdrant and a local LLM to answer shopping and policy questions.

## What is implemented?

- User registration, login, addresses and admin permissions.
- Product catalog, cart, checkout, discounts and order cancellation.
- Semantic search, BM25, hybrid search (RRF) and reranking.
- Product RAG and Markdown policy RAG.
- Direct retrieval, decomposition, multi-query, HyDE and adaptive fallback.
- Optional evidence correction and answer verification, citation checks, and evaluation datasets.
- Read-only shopping agent with native tool calling for product search, stock and store policies, plus citation ID checks and trace-based evaluation.

The AI tools are read-only for store operations. The agent saves short-term conversation history in SQL and can save explicitly expressed long-term shopping preferences in Qdrant. Product RAG and the agent share product search, but have separate answer-generation flows. Customer order tools and approved business write actions are next steps. Payments and notifications are simulations, not real transactions.

## Start learning

| Guide | Read this to understand |
| --- | --- |
| [1. Setup](docs/01-setup.md) | Installation, configuration and example API requests |
| [2. Backend](docs/02-backend.md) | Architecture, auth, SQL tables, catalog, cart, orders, payments and events |
| [3. AI search and indexing](docs/03-ai-search.md) | Models, Qdrant, indexing, BM25, RRF and reranking |
| [4. RAG](docs/04-rag.md) | Product and document RAG, retrieval strategies, corrective retrieval and guardrails |
| [5. Testing](docs/05-testing.md) | Automated tests, evaluation, troubleshooting and next steps |
| [6. Agent](docs/06-agent.md) | Tool calling, registry, executor, state, product and policy tools, short-term and long-term memory |

Each guide uses simple examples, real file and object names, and diagrams.

## Quick start

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
alembic upgrade head
python -m uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000/docs for Swagger. For AI features, follow [Setup](docs/01-setup.md) to seed data, index products and policies, and start Ollama.

## Technology

| Tool | Why it is used |
| --- | --- |
| FastAPI | HTTP API and validation |
| SQLAlchemy and Alembic | Database access and migrations |
| SQLite / PostgreSQL | Live business data |
| Qdrant | Vector search |
| Sentence Transformers | Embeddings and reranking |
| Ollama | Local LLM generation |
| Pytest | Automated tests |

The project is designed for learning. It is not a production shopping application.
