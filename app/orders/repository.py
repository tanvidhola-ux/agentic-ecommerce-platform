# app/orders/repository.py
from abc import ABC, abstractmethod
from decimal import Decimal
from typing import List, Optional
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from app.orders.models import Cart, CartItem, Order, OrderItem
from app.orders.entities import CartEntity, CartItemEntity, OrderEntity, OrderItemEntity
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
    async def update_order_status_and_restock(
        self, order_id: int, new_order_status: str, new_payment_status: str
    ) -> OrderEntity:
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
        )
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
    ) -> OrderEntity:
        cart_query = select(Cart).where(Cart.user_id == user_id).options(
            selectinload(Cart.items).selectinload(CartItem.product)
        )
        cart = (await self.db.execute(cart_query)).scalars().first()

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
        await self.db.commit()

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

    async def update_order_status_and_restock(
        self, order_id: int, new_order_status: str, new_payment_status: str
    ) -> OrderEntity:
        query = (
            select(Order)
            .where(Order.id == order_id)
            .options(selectinload(Order.items).selectinload(OrderItem.product))
        )
        order = (await self.db.execute(query)).scalars().first()
        for item in order.items:
            if item.product:
                item.product.stock += item.quantity
                if item.product.stock > 0:
                    item.product.is_available = True
        order.order_status = new_order_status
        order.payment_status = new_payment_status
        await self.db.commit()
        return self._to_order_entity(order)

    async def get_order_by_tracking_id_admin(self, tracking_id: str) -> Optional[OrderEntity]:
        query = (
            select(Order)
            .where(Order.order_id == tracking_id)
            .options(selectinload(Order.items).selectinload(OrderItem.product))
        )
        order = (await self.db.execute(query)).scalars().first()
        return self._to_order_entity(order) if order else None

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
