# app/orders/repository.py
from fastapi import HTTPException
from abc import ABC, abstractmethod
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import List, Optional, Tuple
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.orders.models import (
    Cart,
    CartItem,
    CheckoutIdempotencyRecord,
    Order,
    OrderItem,
)
from app.orders.entities import (
    quantize_money,
    CartEntity,
    CartItemEntity,
    CheckoutClaimEntity,
    OrderEntity,
    OrderItemEntity,
)
from app.catalog.models import Product
from app.auth.models import UserAddress


class AbstractOrderRepository(ABC):
    @abstractmethod
    async def get_or_create_cart(self, user_id: int) -> CartEntity:
        pass

    @abstractmethod
    async def add_or_update_cart_item(self, cart_id: int, product_id: int, quantity: int) -> None:
        pass

    @abstractmethod
    async def update_cart_item_qty(self, item_id: int, user_id: int, new_qty: int) -> CartEntity:
        pass

    @abstractmethod
    async def delete_cart_item(self, item_id: int, user_id: int) -> CartEntity:
        pass

    @abstractmethod
    async def get_user_address(self, address_id: int, user_id: int) -> Optional[str]:
        pass

    @abstractmethod
    async def create_order_from_cart(
        self,
        user_id: int,
        order_tracking_id: str,
        shipping_address: str,
        payment_method: str,
        payment_status: str,
        total_price: Decimal,
        idempotency_key: Optional[str] = None,
        expected_items: list[dict] | None = None,
    ) -> OrderEntity:
        pass

    @abstractmethod
    async def get_order_history(self, user_id: int) -> List[OrderEntity]:
        pass

    @abstractmethod
    async def get_order_by_tracking_id(self, tracking_id: str, user_id: int) -> Optional[OrderEntity]:
        pass

    @abstractmethod
    async def get_order_by_idempotency_key(self, key: str, user_id: int) -> Optional[OrderEntity]:
        pass

    @abstractmethod
    async def claim_checkout(
        self, user_id: int, key: str, request_fingerprint: str
    ) -> Tuple[bool, Optional[CheckoutClaimEntity]]:
        pass

    @abstractmethod
    async def get_checkout_claim(
        self, user_id: int, key: str
    ) -> Optional[CheckoutClaimEntity]:
        pass

    @abstractmethod
    async def complete_checkout_claim(
        self, user_id: int, key: str, order_id: int
    ) -> None:
        pass

    @abstractmethod
    async def fail_checkout_claim(
        self, user_id: int, key: str, failure_status: int, failure_message: str
    ) -> None:
        pass

    @abstractmethod
    async def cancel_order_and_restock(
        self,
        order_id: int,
        user_id: int,
        expected_status: str,
        payment_status: str,
    ) -> Optional[OrderEntity]:
        pass

class SQLAlchemyOrderRepository(AbstractOrderRepository):
    def __init__(self, db: AsyncSession):
        self.db = db

    def _to_cart_entity(self, cart: Cart) -> CartEntity:
        items = [
            CartItemEntity(
                id=item.id,
                product_id=item.product_id,
                quantity=item.quantity,
                product_name=item.product.name if item.product else "",
                product_price=item.product.price if item.product else 0.0,
                product_stock=item.product.stock if item.product else 0,
                is_available=item.product.is_available if item.product else False,
            )
            for item in cart.items
        ]
        return CartEntity(id=cart.id, user_id=cart.user_id, items=items)

    def _to_order_entity(self, order: Order) -> OrderEntity:
        items = [
            OrderItemEntity(
                id=item.id,
                product_id=item.product_id,
                quantity=item.quantity,
                price_at_purchase=item.price_at_purchase,
                product_name=item.product.name if item.product else "Deleted Product",
            )
            for item in order.items
        ]
        return OrderEntity(
            id=order.id,
            order_id=order.order_id,
            user_id=order.user_id,
            shipping_address=order.shipping_address,
            payment_method=order.payment_method,
            payment_status=order.payment_status,
            order_status=order.order_status,
            total_price=order.total_price,
            created_at=order.created_at,
            items=items,
        )

    async def get_or_create_cart(self, user_id: int) -> CartEntity:
        query = select(Cart).where(Cart.user_id == user_id).options(
            selectinload(Cart.items).selectinload(CartItem.product)
        ).execution_options(populate_existing=True)
        result = await self.db.execute(query)
        cart = result.scalars().first()
        if not cart:
            cart = Cart(user_id=user_id)
            self.db.add(cart)
            await self.db.commit()
            result = await self.db.execute(query)
            cart = result.scalars().first()
        return self._to_cart_entity(cart)

    async def add_or_update_cart_item(self, cart_id: int, product_id: int, quantity: int) -> None:
        query = select(CartItem).where(
            CartItem.cart_id == cart_id, CartItem.product_id == product_id
        )
        result = await self.db.execute(query)
        existing = result.scalars().first()
        if existing:
            existing.quantity = quantity
        else:
            self.db.add(CartItem(cart_id=cart_id, product_id=product_id, quantity=quantity))
        await self.db.commit()

    async def update_cart_item_qty(self, item_id: int, user_id: int, new_qty: int) -> CartEntity:
        query = select(CartItem).where(CartItem.id == item_id).options(
            selectinload(CartItem.cart), selectinload(CartItem.product)
        )
        result = await self.db.execute(query)
        item = result.scalars().first()
        if not item:
            raise LookupError("Cart item not found.")
        if item.cart.user_id != user_id:
            raise PermissionError("You do not have permission to modify this item.")
        if new_qty <= 0:
            await self.db.delete(item)
        else:
            if not item.product:
                raise LookupError("Cart product no longer exists.")
            if new_qty > item.product.stock:
                raise ValueError(
                    f"Only {item.product.stock} items available in stock. You requested {new_qty}."
                )
            item.quantity = new_qty
        await self.db.commit()
        return await self.get_or_create_cart(user_id)

    async def delete_cart_item(self, item_id: int, user_id: int) -> CartEntity:
        query = select(CartItem).where(CartItem.id == item_id).options(selectinload(CartItem.cart))
        result = await self.db.execute(query)
        item = result.scalars().first()
        if not item:
            raise LookupError("Cart item not found.")
        if item.cart.user_id != user_id:
            raise PermissionError("You do not have permission to delete this item.")
        await self.db.delete(item)
        await self.db.commit()
        return await self.get_or_create_cart(user_id)

    async def get_user_address(self, address_id: int, user_id: int) -> Optional[str]:
        query = select(UserAddress).where(
            UserAddress.id == address_id, UserAddress.user_id == user_id
        )
        result = await self.db.execute(query)
        addr = result.scalars().first()
        if not addr:
            return None
        return (
            f"{addr.full_name}, {addr.street_address}, "
            f"{addr.city}, {addr.state} - {addr.postal_code}, {addr.country}"
        )

    async def create_order_from_cart(
        self,
        user_id: int,
        order_tracking_id: str,
        shipping_address: str,
        payment_method: str,
        payment_status: str,
        total_price: Decimal,
        idempotency_key: Optional[str] = None,
        expected_items: list[dict] | None = None,
    ) -> OrderEntity:
        cart_query = select(Cart).where(Cart.user_id == user_id).options(
            selectinload(Cart.items).selectinload(CartItem.product)
        ).execution_options(populate_existing=True)
        cart = (await self.db.execute(cart_query)).scalars().first()

        if expected_items is not None:
            actual = sorted([
                {"product_id": i.product_id, "name": i.product.name,
                 "quantity": i.quantity, "unit_price": str(quantize_money(i.product.price))}
                for i in cart.items
            ], key=lambda i: i["product_id"]) if cart else []
            if actual != expected_items:
                raise HTTPException(409, "Cart changed; request a new approval.")
        order_items = []
        for cart_item in cart.items:
            stmt = (
                update(Product)
                .where(
                    Product.id == cart_item.product_id,
                    Product.is_available == True,
                    Product.stock >= cart_item.quantity,
                )
                .values(stock=Product.stock - cart_item.quantity)
            )
            if expected_items is not None:
                expected = next(i for i in expected_items if i["product_id"] == cart_item.product_id)
                stmt = stmt.where(Product.price == Decimal(expected["unit_price"]))
            result = await self.db.execute(stmt)
            if result.rowcount == 0:
                await self.db.rollback()
                product_name = cart_item.product.name if cart_item.product else "Unknown product"
                raise ValueError(f"Insufficient stock for '{product_name}'.")

            order_items.append(
                OrderItem(
                    product_id=cart_item.product.id,
                    quantity=cart_item.quantity,
                    price_at_purchase=cart_item.product.price,
                )
            )
            await self.db.delete(cart_item)

        new_order = Order(
            order_id=order_tracking_id,
            user_id=user_id,
            shipping_address=shipping_address,
            payment_method=payment_method,
            payment_status=payment_status,
            order_status="Processing",
            total_price=total_price,
            idempotency_id=idempotency_key,
            items=order_items,
        )
        self.db.add(new_order)
        try:
            await self.db.commit()
        except IntegrityError:
            await self.db.rollback()
            if idempotency_key:
                existing = await self.get_order_by_idempotency_key(idempotency_key, user_id)
                if existing:
                    return existing
            raise

        final_query = select(Order).where(Order.id == new_order.id).options(
            selectinload(Order.items).selectinload(OrderItem.product)
        )
        saved_order = (await self.db.execute(final_query)).scalars().first()
        return self._to_order_entity(saved_order)

    async def get_order_history(self, user_id: int) -> List[OrderEntity]:
        query = (
            select(Order)
            .where(Order.user_id == user_id)
            .options(selectinload(Order.items).selectinload(OrderItem.product))
            .order_by(Order.created_at.desc())
        )
        result = await self.db.execute(query)
        return [self._to_order_entity(o) for o in result.scalars().all()]

    async def get_order_by_tracking_id(self, tracking_id: str, user_id: int) -> Optional[OrderEntity]:
        query = (
            select(Order)
            .where(Order.order_id == tracking_id, Order.user_id == user_id)
            .options(selectinload(Order.items).selectinload(OrderItem.product))
        )
        result = await self.db.execute(query)
        order = result.scalars().first()
        return self._to_order_entity(order) if order else None

    def _to_checkout_claim_entity(
        self, record: CheckoutIdempotencyRecord
    ) -> CheckoutClaimEntity:
        return CheckoutClaimEntity(
            user_id=record.user_id,
            idempotency_key=record.idempotency_key,
            request_fingerprint=record.request_fingerprint,
            status=record.status,
            order=self._to_order_entity(record.order) if record.order else None,
            failure_status=record.failure_status,
            failure_message=record.failure_message,
            lease_expires_at=record.lease_expires_at,
        )

    async def get_checkout_claim(
        self, user_id: int, key: str
    ) -> Optional[CheckoutClaimEntity]:
        query = (
            select(CheckoutIdempotencyRecord)
            .where(
                CheckoutIdempotencyRecord.user_id == user_id,
                CheckoutIdempotencyRecord.idempotency_key == key,
            )
            .options(
                selectinload(CheckoutIdempotencyRecord.order)
                .selectinload(Order.items)
                .selectinload(OrderItem.product)
            )
        )
        record = (await self.db.execute(query)).scalars().first()
        claim = self._to_checkout_claim_entity(record) if record else None
        await self.db.commit()
        return claim

    async def claim_checkout(
        self, user_id: int, key: str, request_fingerprint: str
    ) -> Tuple[bool, Optional[CheckoutClaimEntity]]:
        now = datetime.now(timezone.utc)
        lease_expires_at = now + timedelta(minutes=10)
        dialect_name = self.db.get_bind().dialect.name
        values = {
            "user_id": user_id,
            "idempotency_key": key,
            "request_fingerprint": request_fingerprint,
            "status": "processing",
            "lease_expires_at": lease_expires_at,
        }
        if dialect_name == "sqlite":
            statement = sqlite_insert(CheckoutIdempotencyRecord).values(**values)
        elif dialect_name == "postgresql":
            statement = postgresql_insert(CheckoutIdempotencyRecord).values(**values)
        else:
            raise RuntimeError(f"Unsupported checkout idempotency database: {dialect_name}")
        statement = statement.on_conflict_do_nothing(
            index_elements=["user_id", "idempotency_key"]
        )
        result = await self.db.execute(statement)
        await self.db.commit()
        if result.rowcount == 1:
            return True, None

        existing = await self.get_checkout_claim(user_id, key)
        if not existing:
            raise RuntimeError("Checkout idempotency claim disappeared after conflict.")
        if (
            existing.request_fingerprint is not None
            and existing.request_fingerprint != request_fingerprint
        ):
            return False, existing

        expires_at = existing.lease_expires_at
        if expires_at and expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if existing.status == "processing" and expires_at and expires_at <= now:
            reclaim = await self.db.execute(
                update(CheckoutIdempotencyRecord)
                .where(
                    CheckoutIdempotencyRecord.user_id == user_id,
                    CheckoutIdempotencyRecord.idempotency_key == key,
                    CheckoutIdempotencyRecord.status == "processing",
                    CheckoutIdempotencyRecord.lease_expires_at <= now,
                )
                .values(lease_expires_at=lease_expires_at)
            )
            await self.db.commit()
            if reclaim.rowcount == 1:
                return True, existing
        return False, existing

    async def complete_checkout_claim(
        self, user_id: int, key: str, order_id: int
    ) -> None:
        await self.db.execute(
            update(CheckoutIdempotencyRecord)
            .where(
                CheckoutIdempotencyRecord.user_id == user_id,
                CheckoutIdempotencyRecord.idempotency_key == key,
                CheckoutIdempotencyRecord.status == "processing",
            )
            .values(
                status="completed",
                order_id=order_id,
                failure_status=None,
                failure_message=None,
                lease_expires_at=None,
            )
        )
        await self.db.commit()

    async def fail_checkout_claim(
        self, user_id: int, key: str, failure_status: int, failure_message: str
    ) -> None:
        await self.db.execute(
            update(CheckoutIdempotencyRecord)
            .where(
                CheckoutIdempotencyRecord.user_id == user_id,
                CheckoutIdempotencyRecord.idempotency_key == key,
                CheckoutIdempotencyRecord.status == "processing",
            )
            .values(
                status="failed",
                failure_status=failure_status,
                failure_message=failure_message[:500],
                lease_expires_at=None,
            )
        )
        await self.db.commit()

    async def get_order_by_idempotency_key(
        self, key: str, user_id: int
    ) -> Optional[OrderEntity]:
        query = (
            select(Order)
            .where(Order.idempotency_id == key, Order.user_id == user_id)
            .options(selectinload(Order.items).selectinload(OrderItem.product))
        )
        order = (await self.db.execute(query)).scalars().first()
        return self._to_order_entity(order) if order else None

    async def cancel_order_and_restock(
        self,
        order_id: int,
        user_id: int,
        expected_status: str,
        payment_status: str,
    ) -> Optional[OrderEntity]:
        result = await self.db.execute(
            update(Order)
            .where(
                Order.id == order_id,
                Order.user_id == user_id,
                Order.order_status == expected_status,
                Order.order_status.in_(["Pending", "Processing"]),
            )
            .values(order_status="Cancelled", payment_status=payment_status)
        )
        if result.rowcount != 1:
            await self.db.rollback()
            return None

        items = await self.db.execute(
            select(OrderItem.product_id, OrderItem.quantity).where(
                OrderItem.order_id == order_id
            )
        )
        for product_id, quantity in items.all():
            if product_id is not None:
                await self.db.execute(
                    update(Product)
                    .where(Product.id == product_id)
                    .values(stock=Product.stock + quantity)
                )

        await self.db.commit()
        order_query = (
            select(Order)
            .where(Order.id == order_id, Order.user_id == user_id)
            .options(selectinload(Order.items).selectinload(OrderItem.product))
        )
        saved_order = (await self.db.execute(order_query)).scalars().first()
        return self._to_order_entity(saved_order) if saved_order else None

    async def get_order_by_tracking_id_admin(self, tracking_id: str) -> Optional[OrderEntity]:
        query = (
            select(Order)
            .where(Order.order_id == tracking_id)
            .options(
                selectinload(Order.items).selectinload(OrderItem.product),
                selectinload(Order.user),
            )
        )
        order = (await self.db.execute(query)).scalars().first()
        if not order:
            return None
        entity = self._to_order_entity(order)
        entity.user_email = order.user.email
        return entity

    async def update_order_status(self, order_id: int, new_status: str) -> OrderEntity:
        query = (
            select(Order)
            .where(Order.id == order_id)
            .options(selectinload(Order.items).selectinload(OrderItem.product))
        )
        order = (await self.db.execute(query)).scalars().first()
        order.order_status = new_status.capitalize()
        await self.db.commit()
        return self._to_order_entity(order)
