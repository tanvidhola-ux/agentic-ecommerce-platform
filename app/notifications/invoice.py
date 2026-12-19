# app/notifications/invoice.py
import copy
from dataclasses import dataclass, field
from typing import List


@dataclass
class InvoicePrototype:
    """Master Invoice Template (Prototype Pattern)."""
    header: str = "=== AGENTIC E-COMMERCE OFFICIAL INVOICE ==="
    footer: str = "Thank you for shopping with us! Support: support@agentic-ecom.com"
    order_id: str = ""
    customer_email: str = ""
    shipping_address: str = ""
    items_summary: List[str] = field(default_factory=list)
    total_price: float = 0.0

    def clone(self) -> "InvoicePrototype":
        return copy.deepcopy(self)

    def render(self) -> str:
        items_text = "\n  - ".join(self.items_summary) if self.items_summary else "No items"
        return (
            f"{self.header}\n"
            f"Order ID: {self.order_id}\n"
            f"Customer: {self.customer_email}\n"
            f"Ship To:  {self.shipping_address}\n"
            f"Items:\n  - {items_text}\n"
            f"Total Paid: ₹{self.total_price}\n"
            f"{self.footer}"
        )


# Single master prototype kept in RAM
BASE_INVOICE_TEMPLATE = InvoicePrototype()


class InvoiceBuilder:
    """Step-by-step Invoice Customizer (Builder Pattern)."""
    def __init__(self):
        self._invoice = BASE_INVOICE_TEMPLATE.clone()  # Clone prototype!

    def set_order_id(self, order_id: str) -> "InvoiceBuilder":
        self._invoice.order_id = order_id
        return self

    def set_customer(self, email: str, address: str) -> "InvoiceBuilder":
        self._invoice.customer_email = email
        self._invoice.shipping_address = address
        return self

    def set_items(self, items: List[str]) -> "InvoiceBuilder":
        self._invoice.items_summary = items
        return self

    def set_total(self, total: float) -> "InvoiceBuilder":
        self._invoice.total_price = total
        return self

    def build(self) -> str:
        return self._invoice.render()
