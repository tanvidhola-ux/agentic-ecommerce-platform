# 07. Discounts and payments

[Guide index](../README.md)

Both components use interchangeable concrete implementations behind an abstract interface. Factory constructs the selected class; registry maps names to classes. They intentionally keep pricing and payment behavior outside the LLM.

## Discounts

| File | Symbols |
| --- | --- |
| [discounts/entities.py](../../app/discounts/entities.py) | DiscountEntity.is_valid_for |
| [models.py](../../app/discounts/models.py), [schemas.py](../../app/discounts/schemas.py) | Discount, DiscountCreate/Out |
| [repository.py](../../app/discounts/repository.py) | abstract and SQL repository, lookup/list/increment |
| [factory.py](../../app/discounts/factory.py) | AbstractDiscountStrategy, DiscountStrategyFactory |
| [strategies.py](../../app/discounts/strategies.py) | PercentageDiscountStrategy, FlatDiscountStrategy, BankOfferStrategy |
| [service.py](../../app/discounts/service.py), [router.py](../../app/discounts/router.py) | DiscountService, admin create/public list |

```mermaid
classDiagram
    class AbstractDiscountStrategy {
      <<abstract>>
      +calculate_discount_amount(discount, total)
    }
    class DiscountStrategyFactory {
      -_registry
      +register(type)
      +get_strategy(discount)
    }
    AbstractDiscountStrategy <|-- PercentageDiscountStrategy
    AbstractDiscountStrategy <|-- FlatDiscountStrategy
    AbstractDiscountStrategy <|-- BankOfferStrategy
    DiscountStrategyFactory ..> AbstractDiscountStrategy : constructs
    DiscountService --> DiscountStrategyFactory
    DiscountService --> AbstractDiscountRepository
    AbstractDiscountRepository <|-- SQLAlchemyDiscountRepository
```

Rules: active, not expired, usage below cap, subtotal >= minimum. Code is normalized uppercase at persistence/lookup. An explicitly requested invalid coupon raises 400. With no code, service iterates active applicable offers, computes amount per strategy and chooses greatest positive amount. List endpoint filters active flag, not all eligibility conditions for a specific cart.

```mermaid
sequenceDiagram
    participant O as OrderService
    participant S as DiscountService
    participant R as Discount repository
    participant F as DiscountStrategyFactory
    participant T as Concrete strategy
    O->>S: calculate_best_or_selected_discount(subtotal, code)
    S->>R: get_by_code or list_active_discounts
    R-->>S: discount entities
    loop each eligible offer (one for explicit code)
        S->>S: is_valid_for(subtotal)
        S->>F: get_strategy(discount)
        F-->>S: strategy instance
        S->>T: calculate_discount_amount
        T-->>S: Decimal amount
    end
    S-->>O: (best_amount, applied_discount)
```

Example subtotal 10,000: 10% coupon capped at 700 yields 700; flat 900 yields 900; auto-pick flat 900 if both eligible. BankOffer uses same arithmetic as percentage; no real card/bank eligibility verification is implemented. Calculations round with Decimal to cents and cap at order total. Usage count increments after checkout, not during a quote.

## Payment gateways

Read [payments/factory.py](../../app/payments/factory.py) and [payments/strategies.py](../../app/payments/strategies.py).

```mermaid
classDiagram
    class AbstractPaymentGateway {
      <<abstract>>
      +charge(amount, idempotency_key)
      +refund(transaction_id, amount, idempotency_key)
    }
    class PaymentGatewayFactory {
      -_registry
      +register(method)
      +get_gateway(method)
    }
    class PaymentResult {
      +success
      +transaction_id
      +status
      +message
    }
    AbstractPaymentGateway <|-- CashOnDeliveryGateway
    AbstractPaymentGateway <|-- StripeGateway
    AbstractPaymentGateway <|-- RazorpayGateway
    PaymentGatewayFactory ..> AbstractPaymentGateway : creates
    AbstractPaymentGateway ..> PaymentResult : returns
    OrderService --> PaymentGatewayFactory
```

| Method | charge result | refund result |
| --- | --- | --- |
| cod / cash on delivery | Pending | Cancelled, no charged money |
| stripe | Paid; amount x100 integer conversion | Refunded |
| razorpay | Paid; amount x100 paise conversion | Refunded |

These are **simulations**, not SDK/network integrations. `_transaction_id` uses a stable hash suffix when an idempotency key is provided or a UUID suffix otherwise. The interface resembles an adapter boundary: a real provider can be wrapped later without changing basic service calls. The real provider's currency semantics, transaction references, signature validation, webhooks, retry policies and idempotency must be implemented and tested then.

```mermaid
sequenceDiagram
    participant O as OrderService
    participant F as PaymentGatewayFactory
    participant G as Concrete gateway
    O->>F: get_gateway(payment_method)
    F->>F: registry lookup and instantiate
    F-->>O: AbstractPaymentGateway implementation
    O->>G: charge(Decimal total, provider_key)
    G-->>O: PaymentResult
    Note over O,G: No external payment is made
```

## Extend and test

- Discount: subclass ABC, register a type in strategies.py, allow it in DiscountCreate validation, define eligibility and tests. Import strategy modules at startup. Factory still needs no algorithm-specific if/else.
- Payment: implement charge/refund, register method and normalize arguments. Unit test success, failure, stable keys, precision. For real integration use sandbox/test accounts, never credentials in source or test logs.
- Current limitations include float discount storage, non-atomic usage limits under concurrency, mock gateways and no stored actual provider transaction ID. For a tiny static set, plain functions or a dict mapping names to callables could be simpler than classes; a formal interface is helpful when each strategy has independent state or dependencies.
