# 🛒 Agentic E-Commerce Platform Backend

Welcome to the **Agentic E-Commerce Platform Backend**—a high-performance, secure, and type-safe Modular Monolith built with **FastAPI**, **SQLAlchemy 2.0**, **Alembic**, and **PostgreSQL/SQLite**.

This application serves as the core transactional engine for a modern e-commerce platform. It is designed to run seamlessly in high-concurrency environments and is fully optimized to act as the tool-calling resource server for **Autonomous AI Agents** (via standardized OAuth2/OpenAPI specs).

---

## 🏗️ System Architecture & Design Patterns

This project is built using a **Modular Monolith** architecture. All business domains (Authentication, Product Catalog, and Cart/Orders) are strictly decoupled at the code level, sharing an in-memory execution space for sub-millisecond query performance:

```text
                            [ Client Browser / AI Agent ]
                                          │
                        (Standard HTTP / OAuth2 Bearer Header)
                                          │
                                          ▼
                                [ FastAPI App Core ]
                                 (Uvicorn ASGI App)
                                          │
          ┌───────────────────────────────┼───────────────────────────────┐
          │                               │                               │
          ▼                               ▼                               ▼
  [ Auth Module ]                [ Catalog Module ]               [ Orders Module ]
  (Bcrypt & JWT Sessions)        (Hybrid SQL-JSON Catalog)        (Carts & Orders Lifecycle)
          │                               │                               │
          └───────────────────────────────┼───────────────────────────────┘
                                          │
                                 (SQLAlchemy Async)
                                          │
                                          ▼
                                [ SQLite / PostgreSQL ]
                                 (Persistent Database)
```

### 🌟 Key Engineering Design Decisions

1. **Asynchronous Execution (ASGI + `asyncpg`/`aiosqlite`):** Built entirely on FastAPI’s non-blocking event loop to handle thousands of concurrent requests with minimal memory overhead—essential for long-duration AI agent tool calls.
2. **Hybrid SQL-JSON Catalog:** Core product pricing, inventory counts, and categories are stored in structured relational columns to enforce referential integrity. Complex, dynamic product attributes (like RAM, size, or color) are stored inside a single relational column using the native **JSON** data type, merging SQL's transactional safety (ACID) with NoSQL's schema flexibility.
3. **State-of-the-Art Dual Token Security:** Short-lived **10-minute Access Tokens** (sent in headers) are paired with long-lived **7-day tracked Refresh Tokens** (stored in secure **HttpOnly Cookies** and tracked inside our database). This grants absolute security (immunity to XSS/JavaScript hijacking) and instant session revocation control.
4. **Dynamic Calculations:** Carts calculate subtotals and grand totals dynamically in memory via Pydantic on-the-fly, preventing database desynchronization.

---

## 📊 Relational Database Schema (3NF)

Our database tables are structured in Third Normal Form (3NF) to guarantee zero data redundancy and absolute relational integrity:

* **`users`**: Core security credentials (`id`, `email`, `hashed_password`, `is_active`, `is_admin`).
* **`user_profiles`**: 1:1 linked personal details (`first_name`, `last_name`, `phone_number`).
* **`user_addresses`**: 1:N linked multi-address shipping book with automatic default resolution (`is_default`).
* **`user_refresh_tokens`**: 1:N tracked login sessions (`token_hash`, `expires_at`, `is_revoked`).
* **`categories`**: Product classifications (`id`, `name`, unique URL `slug`).
* **`products`**: Product details, atomic stock levels (`stock`), and a flexible JSON `attributes` column.
* **`carts`**: 1:1 user shopping baskets.
* **`cart_items`**: 1:N linked product and quantity lists.
* **`orders`**: Historical invoices with secure public tracking IDs (`ORD-2026-XXXXX`), shipping addresses, and state machine statuses (`Processing`, `Shipped`, `Delivered`, `Cancelled`).
* **`order_items`**: Historical order items with **prices snapshotted at the exact moment of purchase** (`price_at_purchase`) to protect legal invoice integrity.

---

## 📂 Project Directory Structure

```text
ecommerce-platform/
├── alembic/                  # Database migration scripts & environment
│   ├── versions/             # Chronological database version files
│   └── env.py                # Async migration engine configuration
├── app/
│   ├── main.py               # FastAPI application entrypoint
│   ├── core/
│   │   ├── config.py         # Centralized Pydantic settings & DB URLs
│   │   └── database.py       # Async SQLAlchemy engine & session factory
│   ├── auth/                 # Authentication & User Management Module
│   │   ├── models.py         # User, UserProfile, UserAddress, UserRefreshToken
│   │   ├── schemas.py        # Request/Response validation models
│   │   ├── security.py       # Bcrypt hashing & JWT signing utilities
│   │   └── router.py         # Register, Login, Refresh, /me, Address routes
│   ├── catalog/              # Product Catalog Module
│   │   ├── models.py         # Category & Product (Hybrid JSON) models
│   │   ├── schemas.py        # Catalog validation & slug Regex rules
│   │   └── router.py         # Category & Product CRUD, Search, Sort, Pagination
│   └── orders/               # Shopping Cart & Order Management Module
│       ├── models.py         # Cart, CartItem, Order, OrderItem models
│       ├── schemas.py        # Dynamic subtotal/total calculators & Order schemas
│       └── router.py         # Cart CRUD, Transactional Checkout, History, Cancel/Refund
├── tests/                    # Automated Pytest Suite
│   ├── conftest.py           # In-memory SQLite fixtures & Dependency Overrides
│   ├── test_auth.py          # Authentication & security tests
│   └── test_catalog_cart.py  # Catalog, search, and cart integration tests
├── alembic.ini               # Alembic CLI configuration
├── requirements.txt          # Project dependencies
└── README.md                 # Project documentation
```

---

## 🚀 Quick Start Guide (Local Setup)

### 1. Clone & Set Up Virtual Environment

```powershell
# Clone the repository
git clone https://github.com/tanvidhola-ux/agentic-ecommerce-platform.git
cd agentic-ecommerce-platform

# Create virtual environment
py -3.12 -m venv .venv

# Activate virtual environment (Windows PowerShell)
.\.venv\Scripts\Activate.ps1
```

### 2. Configure Corporate Network Proxy (Optional - Intel Network)

If running behind a corporate proxy, set your environment variables before installing packages:

```powershell
$env:http_proxy="http://proxy-dmz.intel.com:912"
$env:https_proxy="http://proxy-dmz.intel.com:912"
$env:no_proxy="localhost,127.0.0.1"
```

### 3. Install Dependencies

```powershell
pip install -r requirements.txt
```

### 4. Run Database Migrations

```powershell
alembic upgrade head
```

### 5. Launch the Web Server

```powershell
uvicorn app.main:app --reload
```

* **API Root:** `http://127.0.0.1:8000`
* **Interactive Swagger UI:** `http://127.0.0.1:8000/docs`

---

## 🔌 API Endpoints Summary

### Authentication (`/api/v1/auth`)
* `POST /register` — Register a new user account
* `POST /login` — Authenticate and receive 10m Access Token + 7d HttpOnly Refresh Cookie
* `POST /refresh` — Silently rotate and issue a new Access Token via cookie
* `GET /me` — Get current authenticated user profile
* `POST /addresses` — Add a delivery address to user's address book
* `GET /addresses` — List all saved delivery addresses

### Product Catalog (`/api/v1/catalog`)
* `POST /categories` — Create a new product category
* `GET /categories` — List all categories
* `POST /products` — Create a product with flexible JSON `attributes`
* `GET /products` — Search (`?search=`), filter (`?category_slug=`), sort (`?sort=price_asc`), and paginate (`?page=1&limit=10`)

### Cart & Orders (`/api/v1/orders`)
* `GET /cart` — View persistent cart with dynamic subtotals & grand total
* `POST /cart/items` — Add item to cart (with real-time stock validation)
* `PUT /cart/items/{item_id}` — Update item quantity (`0` deletes item)
* `DELETE /cart/items/{item_id}` — Remove item from cart
* `POST /checkout` — Atomic checkout: validates stock, decrements inventory, snapshots prices, clears cart, generates `ORD-2026-XXXXX`
* `GET /history` — List authenticated user's past order history
* `GET /history/{order_tracking_id}` — Get detailed order invoice
* `POST /history/{order_tracking_id}/cancel` — Cancel order, restock inventory atomically, and trigger payment refund

---

## 🧪 Running Automated Tests

We use **Pytest** with an ephemeral **in-memory SQLite database (`:memory:`)** and FastAPI **Dependency Overrides** to run tests in complete isolation.

```powershell
pytest -v
```

---

## 🗺️ Future Roadmap

* **Phase 6:** Redis caching layer (`Cache-Aside` pattern) for high-read catalog endpoints.
* **Phase 7–10:** Semantic product discovery with dense embeddings (`Qdrant`/`ChromaDB`) and RAG over product manuals/FAQs.
* **Phase 11–15:** Autonomous Shopping Agents built from scratch, LangGraph workflows, and Model Context Protocol (MCP) tool servers.
