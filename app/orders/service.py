# app/orders/service.py
import asyncio
import hashlib
import json
import uuid
from decimal import Decimal
from typing import List, Optional
from fastapi import HTTPException, status

from app.orders.repository import AbstractOrderRepository
from app.orders.entities import (
    CartEntity,
    OrderEntity,
    quantize_money,
)
from app.catalog.repository import AbstractCatalogRepository
from app.orders.states import OrderStateFactory
from app.discounts.service import DiscountService
from app.payments.factory import PaymentGatewayFactory
from app.core.events import event_bus

CHECKOUT_REPLAY_POLL_INTERVAL = 0.05
CHECKOUT_REPLAY_POLL_ATTEMPTS = 100


class OrderService:
    def __init__(
        self,
        repo: AbstractOrderRepository,
        catalog_repo: AbstractCatalogRepository,
        discount_service: DiscountService,
    ):
        self.repo = repo
        self.catalog_repo = catalog_repo
        self.discount_service = discount_service

    async def get_cart(self, user_id: int) -> CartEntity:
        return await self.repo.get_or_create_cart(user_id)

    async def add_to_cart(self, user_id: int, product_id: int, quantity: int) -> CartEntity:
        product = await self.catalog_repo.get_product_by_id(product_id)
        if not product or not product.is_available:
            raise HTTPException(status_code=404, detail="Product not found or unavailable.")

        cart = await self.repo.get_or_create_cart(user_id)
        existing_qty = next((i.quantity for i in cart.items if i.product_id == product_id), 0)
        new_qty = existing_qty + quantity

        if not product.is_in_stock(new_qty):
            raise HTTPException(
                status_code=400,
                detail=f"Only {product.stock} items available in stock. You requested {new_qty}."
            )

        await self.repo.add_or_update_cart_item(cart.id, product_id, new_qty)
        return await self.repo.get_or_create_cart(user_id)


    async def update_cart_item(self, item_id: int, user_id: int, new_qty: int) -> CartEntity:
        try:
            return await self.repo.update_cart_item_qty(item_id, user_id, new_qty)
        except LookupError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))

    async def remove_cart_item(self, item_id: int, user_id: int) -> CartEntity:
        try:
            return await self.repo.delete_cart_item(item_id, user_id)
        except LookupError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))

    async def checkout(
        self,
        user_id: int,
        user_email: str,
        address_id: int,
        payment_method: str,
        idempotency_key: str,
        coupon_code: Optional[str] = None,
        expected_preview: dict | None = None,
    ) -> OrderEntity:
        if expected_preview is not None and payment_method.strip().lower() != "cod":
            raise HTTPException(400, "Approved agent checkout supports cash on delivery only.")
        fingerprint_payload = json.dumps(
            {
                "address_id": address_id,
                "payment_method": payment_method.strip().lower(),
                "coupon_code": coupon_code,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        request_fingerprint = hashlib.sha256(fingerprint_payload.encode("utf-8")).hexdigest()
        owns_claim, existing_claim = await self.repo.claim_checkout(
            user_id, idempotency_key, request_fingerprint
        )

        if existing_claim and existing_claim.request_fingerprint not in (
            None, request_fingerprint
        ):
            raise HTTPException(
                status_code=409,
                detail="Idempotency-Key was already used with different checkout parameters.",
            )

        if not owns_claim:
            claim = existing_claim
            for _ in range(CHECKOUT_REPLAY_POLL_ATTEMPTS):
                if claim and claim.status == "completed":
                    if claim.order:
                        return claim.order
                    raise HTTPException(status_code=500, detail="Completed checkout has no order.")
                if claim and claim.status == "failed":
                    raise HTTPException(
                        status_code=claim.failure_status or 400,
                        detail=claim.failure_message or "Checkout failed.",
                    )
                await asyncio.sleep(CHECKOUT_REPLAY_POLL_INTERVAL)
                claim = await self.repo.get_checkout_claim(user_id, idempotency_key)
                if claim and claim.request_fingerprint not in (None, request_fingerprint):
                    raise HTTPException(
                        status_code=409,
                        detail="Idempotency-Key was already used with different checkout parameters.",
                    )
            raise HTTPException(
                status_code=409,
                detail="Checkout is still processing. Retry with the same Idempotency-Key.",
                headers={"Retry-After": "1"},
            )

        # A previous attempt may have committed the order before it could mark the claim complete.
        existing_order = await self.repo.get_order_by_idempotency_key(idempotency_key, user_id)
        if existing_order:
            await self.repo.complete_checkout_claim(
                user_id, idempotency_key, existing_order.id
            )
            return existing_order

        try:
            quote = await self._calculate_checkout(
                user_id, address_id, payment_method, coupon_code
            )
            if expected_preview is not None and self._preview_data(quote, payment_method, address_id) != expected_preview:
                raise HTTPException(409, "Checkout details changed; request a new approval.")
            gateway = PaymentGatewayFactory.get_gateway(payment_method)
        except ValueError as error:
            await self.repo.fail_checkout_claim(user_id, idempotency_key, 400, str(error))
            raise HTTPException(status_code=400, detail=str(error))
        except HTTPException as error:
            await self.repo.fail_checkout_claim(
                user_id, idempotency_key, error.status_code, str(error.detail)
            )
            raise

        # The provider key stays stable when an expired claim is retried after a timeout.
        provider_key = hashlib.sha256(
            f"{user_id}:{idempotency_key}".encode("utf-8")
        ).hexdigest()
        payment_result = await gateway.charge(quote["final_total"], idempotency_key=provider_key)
        if not payment_result.success:
            message = f"Payment failed: {payment_result.message}"
            await self.repo.fail_checkout_claim(user_id, idempotency_key, 402, message)
            raise HTTPException(status_code=402, detail=message)

        # 6. Create Order, decrement stock, clear cart
        tracking_id = f"ORD-2026-{str(uuid.uuid4())[:8].upper()}"
        try:
            order = await self.repo.create_order_from_cart(
                user_id=user_id,
                order_tracking_id=tracking_id,
                shipping_address=quote["shipping_address"],
                payment_method=payment_method,
                payment_status=payment_result.status,
                total_price=quote["final_total"],
                idempotency_key=idempotency_key,
                **({"expected_items": expected_preview["items"]} if expected_preview else {}),
            )
        except HTTPException as exc:
            if expected_preview is not None:
                await self.repo.fail_checkout_claim(user_id, idempotency_key, exc.status_code, str(exc.detail))
            raise
        await self.repo.complete_checkout_claim(user_id, idempotency_key, order.id)
        if quote["applied_discount"]:
            await self.discount_service.repo.increment_usage(quote["applied_discount"].id)

        # 7. Publish Event (Observer Pattern -> triggers Invoice + Email/SMS/WhatsApp!)
        await event_bus.publish(
            "order_placed",
            {
                "order_id": order.order_id,
                "user_email": user_email,
                "shipping_address": order.shipping_address,
                "items": [f"{i.product_name} x{i.quantity} (₹{i.price_at_purchase})" for i in order.items],
                "total_price": order.total_price,
            },
        )
        return order

    async def get_order_history(self, user_id: int) -> List[OrderEntity]:
        return await self.repo.get_order_history(user_id)

    async def get_order_details(self, tracking_id: str, user_id: int) -> OrderEntity:
        order = await self.repo.get_order_by_tracking_id(tracking_id, user_id)
        if not order:
            raise HTTPException(status_code=404, detail="Order not found.")
        return order

    async def cancel_order(self, tracking_id: str, user_id: int) -> OrderEntity:
        order = await self.get_order_details(tracking_id, user_id)
        if order.order_status.lower() == "cancelled":
            return order
        try:
            state = OrderStateFactory.get_state(order.order_status)
            state.ensure_cancellable()
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error))

        payment_status = "Cancelled"
        if order.payment_status.lower() == "paid":
            gateway = PaymentGatewayFactory.get_gateway(order.payment_method)
            refund_key = hashlib.sha256(
                f"order-cancellation:{order.user_id}:{order.id}".encode("utf-8")
            ).hexdigest()
            refund_result = await gateway.refund(
                order.order_id,
                order.total_price,
                idempotency_key=refund_key,
            )
            if not refund_result.success:
                raise HTTPException(
                    status_code=502,
                    detail=f"Payment refund failed: {refund_result.message}",
                )
            payment_status = refund_result.status

        cancelled_order = await self.repo.cancel_order_and_restock(
            order.id, user_id, order.order_status, payment_status
        )
        if cancelled_order:
            return cancelled_order

        latest_order = await self.repo.get_order_by_tracking_id(tracking_id, user_id)
        if latest_order and latest_order.order_status.lower() == "cancelled":
            return latest_order
        raise HTTPException(
            status_code=409,
            detail="Order status changed while cancellation was being processed.",
        )

    async def advance_order_status(self, tracking_id: str, new_status: str) -> OrderEntity:
        order = await self.repo.get_order_by_tracking_id_admin(tracking_id)
        if not order:
            raise HTTPException(status_code=404, detail="Order not found.")
        if new_status.lower() == "cancelled":
            raise HTTPException(
                status_code=403,
                detail="Order cancellation must be requested by the customer.",
            )
        try:
            state = OrderStateFactory.get_state(order.order_status)
            state.validate_transition(new_status)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        return await self.repo.update_order_status(order.id, new_status)

    async def _calculate_checkout(
        self,
        user_id: int,
        address_id: int,
        payment_method: str,
        coupon_code: Optional[str],
    ) -> dict:
        cart = await self.repo.get_or_create_cart(user_id)
        if not cart.items:
            raise HTTPException(status_code=400, detail="Your shopping cart is empty.")

        for item in cart.items:
            if not item.is_available:
                raise HTTPException(
                    status_code=400,
                    detail=f"Product '{item.product_name}' is unavailable.",
                )
            if item.quantity > item.product_stock:
                raise HTTPException(
                    status_code=400,
                    detail=f"Product '{item.product_name}' only has {item.product_stock} left.",
                )

        shipping_address = await self.repo.get_user_address(address_id, user_id)
        if not shipping_address:
            raise HTTPException(status_code=404, detail="Selected shipping address not found.")

        discount_amt, applied = await self.discount_service.calculate_best_or_selected_discount(
            cart.grand_total, coupon_code
        )
        discount_amt = quantize_money(discount_amt)
        final_total = max(
            Decimal("0.00"), quantize_money(cart.grand_total - discount_amt)
        )
        return {
            "items": sorted([
                {"product_id": i.product_id, "name": i.product_name,
                 "quantity": i.quantity, "unit_price": str(quantize_money(i.product_price))}
                for i in cart.items
            ], key=lambda i: i["product_id"]),
            "subtotal": cart.grand_total,
            "discount_code": applied.code if applied else None,
            "discount_amount": discount_amt,
            "final_total": final_total,
            "items_count": sum(item.quantity for item in cart.items),
            "shipping_address": shipping_address,
            "applied_discount": applied,
        }


    @staticmethod
    def _preview_data(quote, payment_method, address_id):
        return {
            "items": quote["items"], "subtotal": str(quote["subtotal"]),
            "discount_code": quote["discount_code"], "discount_amount": str(quote["discount_amount"]),
            "final_total": str(quote["final_total"]), "address_id": address_id,
            "shipping_address": quote["shipping_address"], "payment_method": payment_method,
        }

    async def checkout_preview(self, user_id, address_id, payment_method="cod", coupon_code=None):
        quote = await self._calculate_checkout(user_id, address_id, payment_method, coupon_code)
        return self._preview_data(quote, payment_method, address_id)
