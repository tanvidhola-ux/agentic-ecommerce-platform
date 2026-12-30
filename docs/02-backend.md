# 2. How the backend works

[Back to project](../README.md) | [Next: AI search](03-ai-search.md)

## Architecture

The application uses a **modular monolith**. Each feature has its own folder, but the modules run in one FastAPI app.

```mermaid
flowchart TD
    U["Customer or admin"] --> A["FastAPI router"]
    A --> AU["AuthService"]
    A --> C["CatalogService"]
    A --> O["OrderService"]
    A --> AI["AI services"]
    AU --> R["Repositories"]
    C --> R
    O --> R
    R --> DB[("SQL")]
    O --> D["DiscountService and payment factory"]
    C --> E["EventBus"]
    O --> E
    E --> N["Notifications"]
    E --> V["Product indexing"]
    V --> Q[("Qdrant")]
    AI --> C
    AI --> Q
    AI --> L["Ollama"]
```

SQL is the source of truth for live accounts, prices, stock and orders. Qdrant only helps search. The AI cannot directly change SQL records.

### Who calls whom?

| File in each module | Purpose |
| --- | --- |
| router.py | Receives API requests and returns responses |
| schemas.py | Checks request data and shapes the response |
| service.py | Runs business rules |
| repository.py | Reads/writes SQL and converts rows into entities |
| models.py | Defines SQL tables |
| entities.py | Plain Python representation of business data |

Open [dependencies.py](../app/core/dependencies.py). Example, simplified:

```python
def get_catalog_service(db):
    repo = SQLAlchemyCatalogRepository(db)
    return CatalogService(repo)
```

This is **dependency injection**. FastAPI supplies the database session. The function constructs the repository and service. The router receives the service instead of knowing how SQL is accessed.

```mermaid
sequenceDiagram
    actor U as Customer
    participant F as FastAPI
    participant D as Dependencies
    participant S as CatalogService
    participant R as CatalogRepository
    participant DB as SQL
    U->>F: GET /catalog/products
    F->>D: get_catalog_service
    D->>R: Create repository with session
    D->>S: Create service with repository
    D-->>F: Service object
    F->>S: list_products
    S->>R: list_products with filters
    R->>DB: SELECT products
    DB-->>R: Rows
    R-->>S: ProductEntity list
    S-->>F: Products
    F-->>U: ProductOut JSON
```

Settings, the database engine and event bus live for the application process. Services and SQL sessions are created per request. Models and vector clients load once on first use in that process. FastAPI's lifespan closes the shared Qdrant client when the app stops.

### Main tables

PK = row ID, FK = reference to another table, UK = unique value.

```mermaid
erDiagram
    USERS ||--o| USER_PROFILES : has
    USERS ||--o{ USER_ADDRESSES : owns
    USERS ||--o{ USER_REFRESH_TOKENS : owns
    USERS ||--o| CARTS : owns
    USERS ||--o{ ORDERS : places
    USERS ||--o{ CHECKOUT_IDEMPOTENCY_RECORDS : owns
    CATEGORIES ||--o{ PRODUCTS : contains
    CARTS ||--o{ CART_ITEMS : contains
    PRODUCTS ||--o{ CART_ITEMS : referenced_by
    ORDERS ||--o{ ORDER_ITEMS : contains
    PRODUCTS o|--o{ ORDER_ITEMS : referenced_by
    ORDERS o|--o| CHECKOUT_IDEMPOTENCY_RECORDS : completed_order
    PRODUCTS {
        int id PK
        int category_id FK
        string slug UK
        decimal price
        int stock
        json attributes
    }
    CART_ITEMS {
        int id PK
        int cart_id FK
        int product_id FK
        int quantity
    }
    ORDER_ITEMS {
        int id PK
        int order_id FK
        int product_id FK
        decimal price_at_purchase
        int quantity
    }
    ORDERS {
        int id PK
        int user_id FK
        string order_id UK
        string order_status
        string payment_status
    }
    DISCOUNTS {
        int id PK
        string code UK
        string discount_type
        float value
    }
```

- Product attributes use JSON for RAM, GPU and other flexible specs.
- Cart totals use live product prices; order items store price at purchase and orders copy the shipping address.
- Checkout keys are unique per user. Discounts have their own table; orders do not store a discount FK.
- Money in products/orders uses Numeric(10,2) and Decimal calculations; some discount and output values still use float.
- [Alembic migrations](../alembic/versions/) manage changes to SQL. Verify foreign-key behavior in SQLite. The test suite does not replace migration tests.

## Authentication

Read [app/auth](../app/auth/) (especially service.py, security.py, repository.py and router.py).

- Register: check email, hash the password with bcrypt, save user, return UserOut without password hash.
- Login: load the user, verify password, make two signed JWT tokens. Save a hash of the refresh token in SQL and return it as an HttpOnly cookie.
- Access token: 10 minutes, used in Bearer Authorization.
- Refresh token: 7 days, used to obtain another access token. AuthService checks the saved token hash, expiry and revocation; no rotation yet.

```mermaid
sequenceDiagram
    actor U as User
    participant R as Auth router
    participant S as AuthService
    participant DB as Auth repository
    participant K as security.py
    U->>R: Login with email and password
    R->>S: login
    S->>DB: get_user_by_email
    DB-->>S: UserEntity
    S->>K: Verify password and sign tokens
    S->>DB: Save refresh token hash
    S-->>R: Tokens
    R-->>U: Access token and refresh cookie
```

get_current_user checks signature, token type, expiry and active user. require_admin additionally checks is_admin. Addresses belong to the authenticated user. Logout revokes refresh tokens; existing access tokens expire naturally. Use strong secrets, HTTPS and never log tokens.

## Catalog and product events

Read [app/catalog](../app/catalog/). Categories group products. The service checks duplicate slugs and valid categories. Admin routes protect writes.

```mermaid
sequenceDiagram
    actor A as Admin
    participant R as Catalog router
    participant S as CatalogService
    participant P as Catalog repository
    participant E as EventBus
    participant I as AI subscriber
    A->>R: Create or update product
    R->>S: Validate and save product
    S->>P: Write to SQL
    P-->>S: Saved ProductEntity
    S->>E: Publish product_upserted
    E->>I: Update product vector
    I-->>E: Done or log failure
    S-->>R: ProductEntity
    R-->>A: ProductOut
```

Partial updates only change supplied fields (model_dump with exclude_unset=True). Deletion publishes product_deleted. Indexing failure does not undo a committed SQL write.

Normal listing filters in SQL using category, name/description substring, brand, price and stock. Attribute text matching and pagination happen in Python. AI search uses the same service to apply **hard filters**.

## Cart, checkout and order state

Read [app/orders](../app/orders/), especially service.py, repository.py and states.py. get_order_service gives OrderService its order repository, catalog repository and DiscountService. Open service.py beside the sequence diagram.

Adding to a cart checks the product and combined quantity. A cart does not reserve stock; price/availability can change. Updating and deleting cart items check ownership. Quantity zero or less removes the row in the repository. Checkout checks the actual stock again.

```mermaid
sequenceDiagram
    actor U as User
    participant S as OrderService
    participant R as Order repository
    participant D as DiscountService
    participant F as PaymentGatewayFactory
    participant G as Gateway
    participant E as EventBus
    U->>S: Checkout with key and address
    S->>R: claim_checkout
    alt Key already used
        R-->>S: Saved claim or order
        S-->>U: Replay result or conflict
    else New claim
        S->>R: Load cart and owned address
        S->>S: Check stock and calculate subtotal
        S->>D: Calculate discount
        D-->>S: Amount and discount
        S->>F: get_gateway
        F-->>S: Gateway object
        S->>G: charge
        G-->>S: PaymentResult
        S->>R: create_order_from_cart
        R-->>S: OrderEntity
        S->>R: complete_checkout_claim
        S->>D: Increment coupon usage if used
        S->>E: Publish order_placed
        S-->>U: OrderOut
    end
```

**Idempotency** means retrying the same checkout request with the same key should not create another order. claim_checkout uses a unique user/key constraint. Different address, payment method or coupon with the same key returns 409. A completed key returns the original order even if the cart changed. A processing claim has a 10-minute lease and waits a bounded time before conflict. Failure is recorded; interrupted completion can recover an already committed order.

During create_order_from_cart, SQL conditionally reduces stock only if enough is available, creates the order/items and clears the cart in one transaction. A failed stock update rolls back those changes. The service charges via a mock gateway first. A SQL rollback cannot reverse a real external charge.

```mermaid
stateDiagram-v2
    [*] --> Processing
    Pending --> Shipped
    Pending --> Cancelled
    Processing --> Shipped
    Processing --> Cancelled
    Shipped --> Delivered
    Delivered --> [*]
    Cancelled --> [*]
```

OrderStateFactory returns a state object that controls allowed transitions. Pending and Processing use ProcessingState. A customer can cancel only their own eligible order. If paid, a simulated refund must succeed first. cancel_order_and_restock changes the expected state and restores stock together. Admin status updates follow allowed transitions, but cannot select Cancelled. A cancelled order retry returns the same order.

Current limits: no real payments, inventory reservation, atomic coupon usage or durable events. Claim, order, claim completion and coupon updates have separate commits. Real deployment needs provider reconciliation, stronger concurrency tests and safe error handling.

## Discounts and payments: Strategy, Factory and Registry

Read [discounts](../app/discounts/) and [payments](../app/payments/).

A **strategy** is a class implementing one algorithm. A **registry** maps a name to a class. A **factory** creates the class based on the name. The service can use the returned object without knowing which concrete class it is.

```mermaid
classDiagram
    class AbstractDiscountStrategy {
        +calculate_discount_amount(discount, total)
    }
    class DiscountStrategyFactory {
        +register(type)
        +get_strategy(discount)
    }
    AbstractDiscountStrategy <|-- PercentageDiscountStrategy
    AbstractDiscountStrategy <|-- FlatDiscountStrategy
    AbstractDiscountStrategy <|-- BankOfferStrategy
    DiscountService --> DiscountStrategyFactory
    DiscountStrategyFactory ..> AbstractDiscountStrategy : creates
```

Example: subtotal 10000, a 10% coupon capped at 700 gives 700. A valid fixed 900 discount gives 900. The service chooses the best valid offer when no coupon is specified. It checks active flag, expiry, usage limit and minimum amount. BankOffer currently has no real bank eligibility test. Usage increases after checkout.

PaymentGatewayFactory works similarly, using AbstractPaymentGateway and charge/refund methods. COD stays Pending; Stripe/Razorpay simulations mark Paid and can simulate refunds. No real provider API is called. Stable keys are used for simulated transaction IDs.

## Events and notifications

[events.py](../app/core/events.py) stores event names and handler lists. It awaits handlers in order; it is not a durable queue.

```mermaid
flowchart LR
    C["CatalogService"] -->|product_upserted or deleted| E["EventBus"]
    O["OrderService"] -->|order_placed| E
    E --> I["AI subscriber updates Qdrant"]
    E --> N["Notification subscriber"]
    N --> B["InvoiceBuilder"]
    B --> P["Clone InvoicePrototype"]
    N --> D["Email, SMS and WhatsApp decorators"]
```

[notifications](../app/notifications/) uses Prototype to clone a base invoice, Builder to fill values, and Decorator to add different message channels. These print to the console. The current template is not a production payment receipt. No cancellation event is published.

## Why use these patterns?

| Choice | Why | Simpler alternative |
| --- | --- | --- |
| Repository and dependency injection | Test service logic without a real SQL repository | Direct SQL/ORM for a tiny CRUD app |
| Strategy, Registry and Factory | Add a discount, gateway or retrieval algorithm without branching factory code | A dictionary of functions for simple algorithms |
| State | Keep order transition rules in one place | State transition table |
| Observer (EventBus) | Catalog and order services do not know subscriber details | Direct function call, or durable queue/outbox for production |
| Builder, Prototype, Decorator | Reuse invoice templates and combine notifications | Dataclass/template and a list of notifier functions |

A modular app is easier for this project than microservices. FastAPI + SQLAlchemy is a choice, not the only choice: Django with its ORM and admin would also work. SQLite is fine for learning; PostgreSQL is better for concurrent deployment. We use SOLID ideas, but do not claim perfect separation: services still use some framework types and repositories commit directly.

See [Setup](01-setup.md) for complete API paths and examples, and [Testing](05-testing.md) for verification.
