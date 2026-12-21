# app/payments/strategies.py
import hashlib
import uuid
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional
from app.payments.factory import AbstractPaymentGateway, PaymentGatewayFactory, PaymentResult


def _transaction_id(prefix: str, idempotency_key: Optional[str]) -> str:
    if idempotency_key:
        stable_suffix = hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()[:16]
        return f"{prefix}_{stable_suffix}"
    return f"{prefix}_{str(uuid.uuid4())[:8]}"


@PaymentGatewayFactory.register("cash on delivery")
@PaymentGatewayFactory.register("cod")
class CashOnDeliveryGateway(AbstractPaymentGateway):
    async def charge(
        self, amount: Decimal, idempotency_key: Optional[str] = None
    ) -> PaymentResult:
        return PaymentResult(
            success=True,
            transaction_id=_transaction_id("COD", idempotency_key).upper(),
            status="Pending",
            message=f"Cash on Delivery scheduled for ₹{amount}."
        )

    async def refund(
        self,
        transaction_id: str,
        amount: Decimal,
        idempotency_key: Optional[str] = None,
    ) -> PaymentResult:
        return PaymentResult(
            success=True,
            transaction_id=_transaction_id("COD-RFND", idempotency_key),
            status="Cancelled",
            message="COD order cancelled. No refund required.",
        )

@PaymentGatewayFactory.register("stripe")
class StripeGateway(AbstractPaymentGateway):
    async def charge(
        self, amount: Decimal, idempotency_key: Optional[str] = None
    ) -> PaymentResult:
        amount_in_cents = int(
            (Decimal(str(amount)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        )
        tx_id = _transaction_id("ch_stripe", idempotency_key)
        return PaymentResult(
            success=True,
            transaction_id=tx_id,
            status="Paid",
            message=f"Stripe charged {amount_in_cents} cents/paise."
        )

    async def refund(
        self,
        transaction_id: str,
        amount: Decimal,
        idempotency_key: Optional[str] = None,
    ) -> PaymentResult:
        return PaymentResult(
            success=True,
            transaction_id=_transaction_id("re_stripe", idempotency_key),
            status="Refunded",
            message=f"Stripe refunded ₹{amount} for {transaction_id}.",
        )

@PaymentGatewayFactory.register("razorpay")
class RazorpayGateway(AbstractPaymentGateway):
    async def charge(
        self, amount: Decimal, idempotency_key: Optional[str] = None
    ) -> PaymentResult:
        amount_in_paise = int(
            (Decimal(str(amount)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        )
        tx_id = _transaction_id("pay_rzp", idempotency_key)
        return PaymentResult(
            success=True,
            transaction_id=tx_id,
            status="Paid",
            message=f"Razorpay captured {amount_in_paise} paise."
        )

    async def refund(
        self,
        transaction_id: str,
        amount: Decimal,
        idempotency_key: Optional[str] = None,
    ) -> PaymentResult:
        return PaymentResult(
            success=True,
            transaction_id=_transaction_id("rfnd_rzp", idempotency_key),
            status="Refunded",
            message=f"Razorpay refunded ₹{amount} for {transaction_id}.",
        )

