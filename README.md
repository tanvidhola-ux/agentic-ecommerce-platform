# Agentic E-commerce Platform

A FastAPI e-commerce backend with product search and Advanced RAG. Learn the backend first, then see how we use embeddings, Qdrant and a local LLM to answer shopping and policy questions.

## What is implemented?

- User registration, login, addresses and admin permissions.
- Product catalog, cart, checkout, discounts and order cancellation.
- Semantic search, BM25, hybrid search (RRF) and reranking.
- Product RAG and Markdown policy RAG.
- Direct retrieval, decomposition, multi-query, HyDE and adaptive fallback.
- Optional evidence correction and answer verification, citation checks, and evaluation datasets.
- LangChain create_agent with native tools and LangGraph product/document RAG, memory and approvals.
- Authenticated cart and order tools with persistent human approval before mutations.

The agent reuses the SQL conversation ID as its LangGraph thread ID. AsyncSqliteSaver keeps conversation history and execution checkpoints; AsyncSqliteStore keeps searchable cross-chat preferences. Both use the same AI SQLite file. SQL still owns users, conversations and approvals; Qdrant remains the product/policy index. Product RAG and the agent share product retrieval. Cart changes and checkout/cancellation need explicit confirmation using the approval endpoint. Checkout via the agent is cash on delivery only; payments and notifications remain simulations.

## Start learning

| Guide | Read this to understand |
| --- | --- |
| [1. Setup](docs/01-setup.md) | Installation, configuration and example API requests |
| [2. Backend](docs/02-backend.md) | Architecture, auth, SQL tables, catalog, cart, orders, payments and events |
| [3. AI search and indexing](docs/03-ai-search.md) | Models, Qdrant, indexing, BM25, RRF and reranking |
| [4. RAG](docs/04-rag.md) | Product and document RAG, retrieval strategies, corrective retrieval and guardrails |
| [5. Testing](docs/05-testing.md) | Automated tests, evaluation, troubleshooting and next steps |
| [6. Agent](docs/06-agent.md) | Native tools, runtime context, multi-step approvals, product and policy tools, memory |

Each guide uses simple examples, real file and object names, and diagrams.

## Quick start

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
alembic upgrade head
python -m uvicorn app.main:app --reload
```

Upgrading an existing installation? Follow [Memory migration](docs/01-setup.md#memory-upgrade) **before starting the server**.

Open http://127.0.0.1:8000/docs for Swagger. For AI features, follow [Setup](docs/01-setup.md) to seed data, index products and policies, and start Ollama.

## Technology

| Tool | Why it is used |
| --- | --- |
| FastAPI | HTTP API and validation |
| SQLAlchemy and Alembic | Database access and migrations |
| SQLite / PostgreSQL | Live business data |
| Qdrant | Product and policy vector search |
| LangChain / ChatOllama | Model calls and typed tools |
| LangGraph / AsyncSqliteSaver / AsyncSqliteStore | Graph orchestration, persistent history, approval and semantic memory |
| Sentence Transformers | Embeddings and reranking |
| Ollama | Local LLM generation |
| Pytest | Automated tests |

The project is designed for learning. It is not a production shopping application.
