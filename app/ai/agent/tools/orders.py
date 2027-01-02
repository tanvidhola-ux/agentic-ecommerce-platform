"""Live order tools and explicit, deterministic approval previews."""
from uuid import uuid4
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from langchain.tools import tool, ToolRuntime
from langgraph.types import interrupt
from app.ai.agent.context import runtime_schema
from app.orders.schemas import CartOut, OrderOut
from app.orders.states import OrderStateFactory


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class AddArguments(Arguments):
    product_id: int = Field(gt=0)
    quantity: int = Field(default=1, ge=1, le=100)


class RemoveArguments(Arguments):
    item_id: int = Field(gt=0, description="Cart item ID from view_cart, not product ID")


class OrderArguments(Arguments):
    order_tracking_id: str = Field(min_length=1, max_length=100)


class CheckoutArguments(Arguments):
    address_id: int = Field(gt=0, description="Customer-provided existing shipping address ID")
    payment_method: Literal["cod"] = "cod"
    coupon_code: str | None = Field(default=None, max_length=100)


WRITE_SCHEMAS = {
    "add_to_cart": AddArguments,
    "remove_from_cart": RemoveArguments,
    "place_order": CheckoutArguments,
    "cancel_order": OrderArguments,
}


def cart_data(cart):
    return CartOut.model_validate(cart).model_dump(mode="json")


def order_data(order):
    # Shipping addresses are not needed in the model context.
    return OrderOut.model_validate(order).model_dump(mode="json", exclude={"shipping_address"})


class OrderTools:
    def __init__(self, service, catalog, user):
        self.service, self.catalog = service, catalog
        self.user_id, self.email = user.id, user.email

    async def view_cart(self):
        return cart_data(await self.service.get_cart(self.user_id))

    async def order_history(self):
        return {"orders": [order_data(o) for o in (await self.service.get_order_history(self.user_id))[:20]]}

    async def get_order_status(self, order_tracking_id):
        return order_data(await self.service.get_order_details(order_tracking_id, self.user_id))

    @staticmethod
    def requires_approval(name):
        return name in WRITE_SCHEMAS

    async def _preview(self, name, args):
        if name == "add_to_cart":
            product = await self.catalog.get_product_details_by_id(args["product_id"])
            if not product.is_available or not product.is_in_stock(args["quantity"]):
                raise HTTPException(400, "Product unavailable")
            return {"product_id": product.id, "name": product.name,
                    "price": str(product.price), "quantity": args["quantity"],
                    "cart": await self.view_cart()}
        if name == "remove_from_cart":
            cart = await self.view_cart()
            item = next((i for i in cart["items"] if i["id"] == args["item_id"]), None)
            if item is None:
                raise HTTPException(404, "Cart item not found")
            return {"item": item}
        if name == "cancel_order":
            order = await self.get_order_status(args["order_tracking_id"])
            try:
                OrderStateFactory.get_state(order["order_status"]).ensure_cancellable()
            except ValueError as exc:
                raise HTTPException(400, "Order cannot be cancelled") from exc
            return {"order": order}
        return await self.service.checkout_preview(self.user_id, **args)

    async def prepare(self, name, arguments):
        try:
            args = WRITE_SCHEMAS[name].model_validate(arguments).model_dump()
            preview = await self._preview(name, args)
        except ValidationError:
            return {"ok": False, "error": "invalid_arguments"}
        except HTTPException as e:
            return {"ok": False, "error": f"preview_failed_{e.status_code}"}
        return {"ok": True, "data": {
            "approval_id": str(uuid4()), "tool": name, "arguments": args, "preview": preview,
        }}

    async def execute(self, proposal):
        name = proposal["tool"]
        args = WRITE_SCHEMAS[name].model_validate(proposal["arguments"]).model_dump()
        try:
            # Re-fetch live data; changed items, prices, address or totals require
            # a fresh approval. Never substitute a new product/order silently.
            if await self._preview(name, args) != proposal["preview"]:
                return {"ok": False, "error": "preview_changed",
                        "message": "Details changed. Nothing was changed by this action; request a new preview."}
            if name == "add_to_cart":
                data = cart_data(await self.service.add_to_cart(self.user_id, **args))
                message = "Item added to your cart."
            elif name == "remove_from_cart":
                data = cart_data(await self.service.remove_cart_item(user_id=self.user_id, **args))
                message = "Item removed from your cart."
            elif name == "cancel_order":
                data = order_data(await self.service.cancel_order(args["order_tracking_id"], self.user_id))
                message = f"Order {data['order_id']} was cancelled."
            elif name == "place_order":
                data = order_data(await self.service.checkout(
                    user_id=self.user_id, user_email=self.email, **args,
                    idempotency_key=proposal["approval_id"], expected_preview=proposal["preview"],
                ))
                message = f"Order {data['order_id']} placed. Total: ₹{data['total_price']} (cash on delivery)."
            else:
                raise ValueError("Unknown action")
            return {"ok": True, "data": data, "message": message}
        except HTTPException as exc:
            return {"ok": False, "error": f"action_failed_{exc.status_code}",
                    "message": "The action failed. Check your cart or orders before retrying."}

async def approved_action(name, args, runtime: ToolRuntime):
    """Interrupt before any mutation. On resume use the exact SQL-authorized preview."""
    ctx = runtime.context
    saved = ctx.approved_proposal
    if saved and saved["tool_call_id"] == runtime.tool_call_id:
        proposal = saved
        if proposal["tool"] != name or proposal["arguments"] != args:
            return {"ok": False, "error": "approval_mismatch"}
    else:
        prepared = await ctx.actions.prepare(name, args)
        if not prepared["ok"]:
            return prepared
        proposal = {**prepared["data"], "tool_call_id": runtime.tool_call_id}

    # The tool restarts on resume. The authorized original proposal comes
    # from the checkpoint, not from a newly generated preview or the model.
    decision = interrupt(proposal)
    if saved is not proposal:
        return {"ok": False, "error": "approval_required"}
    ctx.approved_proposal = None
    if decision is not True:
        return {"ok": False, "error": "customer_rejected", "message": "Action rejected. No changes were made by this action."}
    return await ctx.actions.execute(proposal)


@tool(args_schema=runtime_schema(Arguments))
async def view_cart(runtime: ToolRuntime):
    """View this customer's current cart and cart item IDs."""
    return await runtime.context.actions.view_cart()


@tool(args_schema=runtime_schema(Arguments))
async def order_history(runtime: ToolRuntime):
    """View this customer's recent orders."""
    return await runtime.context.actions.order_history()


@tool(args_schema=runtime_schema(OrderArguments))
async def get_order_status(order_tracking_id: str, runtime: ToolRuntime):
    """Check a known order tracking ID that belongs to this customer."""
    return await runtime.context.actions.get_order_status(order_tracking_id)


@tool(args_schema=runtime_schema(AddArguments))
async def add_to_cart(product_id: int, runtime: ToolRuntime, quantity: int = 1):
    """Propose adding a known product and quantity to the cart. Requires explicit approval."""
    return await approved_action("add_to_cart", {"product_id": product_id, "quantity": quantity}, runtime)


@tool(args_schema=runtime_schema(RemoveArguments))
async def remove_from_cart(item_id: int, runtime: ToolRuntime):
    """Propose removing a known cart item, not a product ID. Requires explicit approval."""
    return await approved_action("remove_from_cart", {"item_id": item_id}, runtime)


@tool(args_schema=runtime_schema(CheckoutArguments))
async def place_order(address_id: int, runtime: ToolRuntime, payment_method: str = "cod", coupon_code: str | None = None):
    """Propose checkout of the entire cart, cash on delivery only, using a known owned address ID. Requires explicit approval."""
    return await approved_action("place_order", {"address_id": address_id, "payment_method": payment_method, "coupon_code": coupon_code}, runtime)


@tool(args_schema=runtime_schema(OrderArguments))
async def cancel_order(order_tracking_id: str, runtime: ToolRuntime):
    """Propose cancelling a known order belonging to this customer. Requires explicit approval."""
    return await approved_action("cancel_order", {"order_tracking_id": order_tracking_id}, runtime)
