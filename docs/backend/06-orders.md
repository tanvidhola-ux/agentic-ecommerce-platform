# 06. Cart, checkout and order lifecycle

[Guide index](../README.md)

## Components

| Source | Role |
| --- | --- |
| [models.py](../../app/orders/models.py) | Cart, CartItem, Order, OrderItem, CheckoutIdempotencyRecord |
| [entities.py](../../app/orders/entities.py) | CartItemEntity.subtotal, CartEntity.grand_total, quantize_money, OrderEntity, CheckoutClaimEntity |
| [schemas.py](../../app/orders/schemas.py) | CartItemCreate, CartOut, OrderCreate, OrderOut, OrderStatusUpdate |
| [repository.py](../../app/orders/repository.py) | AbstractOrderRepository, SQLAlchemyOrderRepository, cart persistence, claim, order transaction, cancellation |
| [service.py](../../app/orders/service.py) | OrderService; checkout facade, cart rules, ownership, lifecycle |
| [states.py](../../app/orders/states.py) | AbstractOrderState, OrderStateFactory, ProcessingState, ShippedState, DeliveredState |
| [router.py](../../app/orders/router.py) | authenticated cart/order endpoints, admin status change |

```mermaid
flowchart TD
    Router[Orders router] --> Guard[get_current_user or require_admin]
    Router --> S[OrderService]
    S --> R[Order repository]
    S --> CR[Catalog repository]
    S --> DS[DiscountService]
    S --> PF[PaymentGatewayFactory]
    S --> SF[OrderStateFactory]
    S --> B[EventBus]
    R --> SQL[(SQL)]
    CR --> SQL
    DS --> SQL
    PF --> P[Mock payment gateways]
    B --> N[Notification subscribers]
```

`get_order_service` in dependencies.py injects order repo, catalog repo and discount service. The repositories normally share the per-request session.

## Cart

```mermaid
sequenceDiagram
    actor U as Customer
    participant H as Orders router
    participant S as OrderService
    participant C as Catalog repository
    participant R as Order repository
    U->>H: POST /orders/cart/items (product_id, quantity)
    H->>S: add_to_cart(user.id, product_id, quantity)
    S->>C: get_product_by_id
    C-->>S: ProductEntity
    S->>R: get_or_create_cart(user.id)
    R-->>S: CartEntity
    S->>S: existing quantity + requested; is_in_stock
    S->>R: add_or_update_cart_item
    R-->>S: commit
    S->>R: get_or_create_cart
    R-->>S: updated CartEntity
    S-->>U: CartOut
```

A cart is created on first access; adding does not reserve/decrement inventory. Cart totals use current linked prices and Decimal rounding to 2 places. Updating qty checks owner in repository, qty <= 0 removes the row; deleting also checks owner. Missing gives 404, wrong owner 403. The present update path raises ValueError for excess quantity without the same HTTP error translation as add; improve this when hardening API errors.

## Checkout: what calls whom

Request includes authenticated user, address_id, payment_method (default cod), optional coupon_code; header Idempotency-Key is required. The service builds a SHA-256 fingerprint of address, normalized payment method and coupon (not cart contents).

```mermaid
sequenceDiagram
    actor U as Customer
    participant H as Router
    participant S as OrderService
    participant R as Order repository
    participant D as DiscountService
    participant F as PaymentGatewayFactory
    participant P as Gateway simulation
    participant B as EventBus
    U->>H: POST /orders/checkout + Idempotency-Key
    H->>S: checkout(user, address, method, key, coupon)
    S->>R: claim_checkout(user, key, fingerprint)
    alt Existing claim
        R-->>S: existing status and fingerprint
        Note over S,R: Mismatch -> 409; completed -> original order; failed -> stored error; processing -> bounded poll
    else Own claim
        S->>R: get_order_by_idempotency_key
        Note over S,R: Recover already committed order if any
        S->>R: get_or_create_cart; get_user_address
        S->>S: validate stock, availability and nonempty cart
        S->>D: calculate_best_or_selected_discount
        D-->>S: discount amount + entity
        S->>F: get_gateway(method)
        F-->>S: concrete gateway
        S->>P: charge(final_total, stable provider key)
        P-->>S: PaymentResult
        S->>R: create_order_from_cart
        Note over R: Conditional stock decrement, insert order/items, clear cart, commit atomically
        R-->>S: OrderEntity
        S->>R: complete_checkout_claim
        S->>D: increment coupon use via repository if applied
        S->>B: publish order_placed
    end
    S-->>H: OrderEntity or HTTP error
    H-->>U: OrderOut
```

### Detailed correctness rules

- `claim_checkout` uses insert-on-conflict-do-nothing for SQLite/PostgreSQL, backed by uniqueness (user_id,key). Owns_claim indicates the winning request. Processing leases expire after 10 minutes; reclaim uses conditional update. Existing processing requests poll up to 100 times at 0.05s intervals; a still-processing claim yields HTTP 409 with Retry-After.
- Completed requests return the saved order; key reused for changed parameters -> 409. Reusing a completed key for a changed cart still returns the original request's order; use a new key for a new checkout intent.
- `_calculate_checkout` checks cart and live product details, validates owned shipping address, calls discount service, rounds subtotal and discount, clamps total >= 0.
- Gateway result failure returns 402 and records claim failure. Payment key is SHA-256(user_id:key), stable on a retry. Current simulated gateways produce deterministic IDs using that key.
- `create_order_from_cart` re-reads the cart and uses UPDATE Product WHERE available AND stock >= qty; failure rolls back stock and pending inserts/deletes. New order starts Processing; items copy price_at_purchase; address is a snapshot.
- Commit order before completing claim; recovery checks existing order if completion was interrupted. Coupon increment and notification happen afterwards. There is no distributed transaction across payment/SQL/notification.

## State pattern and cancellation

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

Pending and Processing share ProcessingState in the registry. Shipped permits Delivered only; Delivered permits nothing. Cancelled is terminal by service guard, not a separate registered class. Admin cannot choose Cancelled; the customer cancellation route checks ownership and current state.

```mermaid
sequenceDiagram
    actor U as Customer
    participant S as OrderService
    participant R as Order repository
    participant F as OrderStateFactory
    participant P as Payment gateway
    U->>S: cancel_order(tracking_id, user.id)
    S->>R: get_order_by_tracking_id(tracking_id, user_id)
    R-->>S: order
    alt Already cancelled
        S-->>U: same order
    else Cancellable status
        S->>F: get_state(status).ensure_cancellable()
        opt Payment was Paid
            S->>P: refund(order.order_id, total, stable cancellation key)
            P-->>S: result (failure -> 502)
        end
        S->>R: cancel_order_and_restock(expected_status, payment_status)
        Note over R: Conditional state transition + stock increment, then commit
        R-->>S: updated order or no match
        Note over S: Re-read on conflict; replay cancelled result or return 409
        S-->>U: OrderOut
    end
```

Order history/detail always constrain user_id; admin status lookup is separate. No order-cancelled event is currently published. No checkout-preview endpoint exists in current code.

## Rebuild/test

Implement cart entities/repo before OrderService; add claims, payment factory and state checks before writing checkout route. Use a test repository or isolated SQL DB; test duplicates and conditional stock changes with parallel requests. `python -m pytest tests/test_catalog_cart.py -q`.

Known limitations: real provider refunds require persisted provider transaction references (currently service passes public order ID). Payment before stock commit can leave an external charge on later failure; cart mutation between quote and commit can change the contents; claim exceptions outside handled failures can leave a lease processing. Coupon usage is not atomically reserved. State update is not conditional like cancellation. Harden these using inventory reservations, quote consistency, provider reconciliation/idempotency, conditional transitions, durable outbox and PostgreSQL contention tests before real money.
