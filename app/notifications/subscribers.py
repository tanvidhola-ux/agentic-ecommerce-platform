# app/notifications/subscribers.py
from typing import Dict, Any
from app.core.events import event_bus
from app.notifications.invoice import InvoiceBuilder
from app.notifications.decorators import (
    EmailNotifierDecorator,
    SMSNotifierDecorator,
    WhatsAppNotifierDecorator,
    BaseNotifier
)


async def handle_order_placed(payload: Dict[str, Any]) -> None:
    """Reacts to 'order_placed' event: builds invoice + sends Email, SMS & WhatsApp!"""
    invoice_text = (
        InvoiceBuilder()
        .set_order_id(payload["order_id"])
        .set_customer(payload["user_email"], payload["shipping_address"])
        .set_items(payload.get("items", []))
        .set_total(payload["total_price"])
        .build()
    )

    # Stack decorators dynamically: Email + SMS + WhatsApp!
    notifier = WhatsAppNotifierDecorator(SMSNotifierDecorator(EmailNotifierDecorator(BaseNotifier())))
    await notifier.send(payload["user_email"], invoice_text)


async def handle_order_cancelled(payload: Dict[str, Any]) -> None:
    """Reacts to 'order_cancelled' event: sends Email + SMS."""
    msg = (
        f"Your order {payload['order_id']} has been cancelled. "
        f"Payment status: {payload['payment_status']}."
    )
    notifier = SMSNotifierDecorator(EmailNotifierDecorator(BaseNotifier()))
    await notifier.send(payload["user_email"], msg)


def register_notification_subscribers() -> None:
    event_bus.subscribe("order_placed", handle_order_placed)
    event_bus.subscribe("order_cancelled", handle_order_cancelled)
