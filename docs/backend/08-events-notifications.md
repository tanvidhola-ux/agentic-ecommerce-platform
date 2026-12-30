# 08. Events, invoices and notifications

[Guide index](../README.md)

## Observer / pub-sub

[app/core/events.py](../../app/core/events.py) defines EventBus and the singleton `event_bus` object. It stores event name -> list of async handlers. subscribe avoids adding the same handler twice, publish awaits each registered handler in order. This is in-process synchronous-in-effect dispatch through async calls, not a queue, worker broker or durable event store.

```mermaid
flowchart LR
    C[CatalogService] -->|product_upserted / product_deleted| E[EventBus]
    O[OrderService] -->|order_placed| E
    E --> A[AI subscribers]
    A --> Q[(Product vector index)]
    E --> N[handle_order_placed]
    N --> I[InvoiceBuilder]
    N --> D[Decorator notifier stack]
```

During app.main import, register_ai_subscribers connects product events and register_notification_subscribers connects order_placed. Emitter knows event name and payload, not the receiving classes. Catalog writes have committed before publishing; AI catches and logs failures in subscriber and uses run_in_threadpool for blocking vector/model work. OrderService publishes after order/claim/coupon work. There is no current order_cancelled publication.

## Invoice and decorator interaction

| Source | Symbols |
| --- | --- |
| [invoice.py](../../app/notifications/invoice.py) | InvoicePrototype.clone/render, BASE_INVOICE_TEMPLATE, InvoiceBuilder fluent setters/build |
| [decorators.py](../../app/notifications/decorators.py) | AbstractNotifier, BaseNotifier, NotifierDecorator and Email/SMS/WhatsApp decorators |
| [subscribers.py](../../app/notifications/subscribers.py) | register_notification_subscribers, async handle_order_placed |
| [AI subscribers](../../app/ai/indexing/subscribers.py) | handle_product_upserted, handle_product_deleted, register_ai_subscribers |

```mermaid
sequenceDiagram
    participant O as OrderService
    participant E as EventBus
    participant H as handle_order_placed
    participant I as InvoiceBuilder
    participant P as BASE_INVOICE_TEMPLATE
    participant W as WhatsApp decorator
    participant S as SMS decorator
    participant M as Email decorator
    participant N as BaseNotifier
    O->>E: publish(order_placed, payload)
    E->>H: handler(payload)
    H->>I: construct
    I->>P: clone (deepcopy)
    H->>I: set_order_id/customer/items/total; build
    I-->>H: invoice text
    H->>W: send(recipient, text)
    W->>S: send
    S->>M: send
    M->>N: send (no-op)
    M-->>S: print email
    S-->>W: print SMS
    W-->>H: print WhatsApp
    H-->>E: done
```

Prototype = copy a base invoice object so each order has independent data. Builder = stepwise setters returning self, finishing in build() which renders text. Decorator = wrap an AbstractNotifier with another notifier implementing the same send method; it forwards then adds behavior. Our nesting prints email, SMS, WhatsApp in that order. Recipient currently email for all channels; no external delivery, PDF rendering or real invoice tax system.

## Extend and test

Register a new async subscriber without changing the publisher only when the payload contract is appropriate. Test handler call order, duplicates and failure behavior; ensure sensitive address/order data is not sent to unrelated systems. New notification channels can implement the same interface. Real delivery needs separate recipient addresses, templates, consent, secrets, provider adapters, retries and redacted logs. Current rendering says Total Paid even for pending COD; do not use as a production payment receipt.

For production reliability prefer transactional outbox (commit event record with domain write), independent worker, deduplication and retries. A process crash can lose current in-memory events. Awaited slow handlers lengthen HTTP latency, and an unhandled subscriber exception may surface after a committed domain write.
