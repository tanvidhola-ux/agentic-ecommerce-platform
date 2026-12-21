# app/orders/service.py
import uuid
from decimal import Decimal, ROUND_HALF_UP
from typing import List, Optional
from fastapi import HTTPException, status

from app.orders.repository import AbstractOrderRepository
from app.orders.entities import CartEntity, OrderEntity, quantize_money
from app.catalog.repository import AbstractCatalogRepository
from app.orders.states import OrderStateFactory
from app.discounts.service import DiscountService
from app.payments.factory import PaymentGatewayFactory
from app.core.events import event_bus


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
        coupon_code: Optional[str] = None,
        idempotency_key: Optional[str] = None,
    ) -> OrderEntity:
        if idempotency_key:
            existing = await self.repo.get_order_by_idempotency_key(idempotency_key, user_id)
            if existing:
                return existing

        # 1. Load cart & verify not empty
        cart = await self.repo.get_or_create_cart(user_id)
        if not cart.items:
            raise HTTPException(status_code=400, detail="Your shopping cart is empty.")

        # 2. Verify shipping address
        shipping_address = await self.repo.get_user_address(address_id, user_id)
        if not shipping_address:
            raise HTTPException(status_code=404, detail="Selected shipping address not found.")

        # 3. Validate stock for all items
        for item in cart.items:
            if item.quantity > item.product_stock:
                raise HTTPException(
                    status_code=400,
                    detail=f"Product '{item.product_name}' only has {item.product_stock} left."
                )

        # 4. Apply Discount (selected coupon OR auto-pick best!)
        discount_amt, applied_discount = await self.discount_service.calculate_best_or_selected_discount(
            cart.grand_total, coupon_code
        )
        discount_amt = Decimal(str(discount_amt)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        final_total = max(
            Decimal("0.00"), quantize_money(cart.grand_total - discount_amt)
        )

        # 5. Charge Payment via Factory + Strategy
        try:
            gateway = PaymentGatewayFactory.get_gateway(payment_method)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

        payment_result = await gateway.charge(final_total)
        if not payment_result.success:
            raise HTTPException(status_code=402, detail=f"Payment failed: {payment_result.message}")

        # 6. Create Order, decrement stock, clear cart
        tracking_id = f"ORD-2026-{str(uuid.uuid4())[:8].upper()}"
        order = await self.repo.create_order_from_cart(
            user_id=user_id,
            order_tracking_id=tracking_id,
            shipping_address=shipping_address,
            payment_method=payment_method,
            payment_status=payment_result.status,
            total_price=final_total,
            idempotency_key=idempotency_key,
        )
        if applied_discount:
            await self.discount_service.repo.increment_usage(applied_discount.id)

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

    async def cancel_order(self, tracking_id: str, user_id: int, user_email: str) -> OrderEntity:
        order = await self.get_order_details(tracking_id, user_id)

        # 1. State Pattern check!
        try:
            state = OrderStateFactory.get_state(order.order_status)
            state.ensure_cancellable()
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

        # 2. Refund if paid
        new_payment_status = "Cancelled"
        if order.payment_status == "Paid":
            gateway = PaymentGatewayFactory.get_gateway(order.payment_method)
            refund_res = await gateway.refund(order.order_id, order.total_price)
            new_payment_status = refund_res.status

        # 3. Update status & restock
        updated_order = await self.repo.update_order_status_and_restock(
            order.id, "Cancelled", new_payment_status
        )

        # 4. Publish cancellation event
        await event_bus.publish(
            "order_cancelled",
            {
                "order_id": updated_order.order_id,
                "user_email": user_email,
                "payment_status": updated_order.payment_status,
            },
        )
        return updated_order

    async def advance_order_status(self, tracking_id: str, new_status: str) -> OrderEntity:
        order = await self.repo.get_order_by_tracking_id_admin(tracking_id)
        if not order:
            raise HTTPException(status_code=404, detail="Order not found.")
        try:
            state = OrderStateFactory.get_state(order.order_status)
            state.validate_transition(new_status)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        return await self.repo.update_order_status(order.id, new_status)

    async def preview_checkout(self, user_id: int, coupon_code: Optional[str] = None) -> dict:
        cart = await self.repo.get_or_create_cart(user_id)
        if not cart.items:
            raise HTTPException(status_code=400, detail="Your shopping cart is empty.")
        discount_amt, applied = await self.discount_service.calculate_best_or_selected_discount(
            cart.grand_total, coupon_code
        )
        discount_amt = quantize_money(discount_amt)
        return {
            "subtotal": cart.grand_total,
            "discount_code": applied.code if applied else None,
            "discount_amount": discount_amt,
            "final_total": max(Decimal("0.00"), quantize_money(cart.grand_total - discount_amt)),
            "items_count": sum(i.quantity for i in cart.items),
        }

