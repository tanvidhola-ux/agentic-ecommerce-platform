# app/payments/strategies.py
import uuid
from decimal import Decimal, ROUND_HALF_UP
from app.payments.factory import AbstractPaymentGateway, PaymentGatewayFactory, PaymentResult


@PaymentGatewayFactory.register("cash on delivery")
@PaymentGatewayFactory.register("cod")
class CashOnDeliveryGateway(AbstractPaymentGateway):
    async def charge(self, amount: Decimal) -> PaymentResult:
        return PaymentResult(
            success=True,
            transaction_id=f"COD-{str(uuid.uuid4())[:8].upper()}",
            status="Pending",
            message=f"Cash on Delivery scheduled for ₹{amount}."
        )

    async def refund(self, transaction_id: str, amount: Decimal) -> PaymentResult:
        return PaymentResult(
            success=True,
            transaction_id=transaction_id,
            status="Cancelled",
            message="COD order cancelled. No refund required."
        )


@PaymentGatewayFactory.register("stripe")
class StripeGateway(AbstractPaymentGateway):
    async def charge(self, amount: Decimal) -> PaymentResult:
        amount_in_cents = int(
            (Decimal(str(amount)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        )
        tx_id = f"ch_stripe_{str(uuid.uuid4())[:8]}"
        return PaymentResult(
            success=True,
            transaction_id=tx_id,
            status="Paid",
            message=f"Stripe charged {amount_in_cents} cents/paise."
        )

    async def refund(self, transaction_id: str, amount: Decimal) -> PaymentResult:
        return PaymentResult(
            success=True,
            transaction_id=f"re_stripe_{str(uuid.uuid4())[:8]}",
            status="Refunded",
            message=f"Stripe refunded ₹{amount} for {transaction_id}."
        )


@PaymentGatewayFactory.register("razorpay")
class RazorpayGateway(AbstractPaymentGateway):
    async def charge(self, amount: Decimal) -> PaymentResult:
        amount_in_paise = int(
            (Decimal(str(amount)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        )
        tx_id = f"pay_rzp_{str(uuid.uuid4())[:8]}"
        return PaymentResult(
            success=True,
            transaction_id=tx_id,
            status="Paid",
            message=f"Razorpay captured {amount_in_paise} paise."
        )

    async def refund(self, transaction_id: str, amount: Decimal) -> PaymentResult:
        return PaymentResult(
            success=True,
            transaction_id=f"rfnd_rzp_{str(uuid.uuid4())[:8]}",
            status="Refunded",
            message=f"Razorpay refunded ₹{amount} for {transaction_id}."
        )
