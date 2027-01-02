"""Native create_agent manages the model/tool loop and routing."""
from langchain.agents import create_agent

from app.ai.agent.context import AgentContext
from app.ai.agent.middleware import ShoppingMiddleware, validation_error
from app.ai.agent.state import AgentState
from app.ai.agent.tools.catalog import search_products, get_product_stock
from app.ai.agent.tools.policies import search_policy
from app.ai.agent.tools.memory import search_memory, save_memory, forget_memory
from app.ai.agent.tools.orders import (
    view_cart, order_history, get_order_status, add_to_cart, remove_from_cart,
    place_order, cancel_order,
)
from app.ai.llm.client import OllamaClient


def build_agent_graph(checkpointer=None, store=None, *, model=None, tools=None):
    if tools is None:
        tools = [search_products, get_product_stock, search_policy, view_cart,
                 order_history, get_order_status, add_to_cart, remove_from_cart,
                 place_order, cancel_order]
        if store is not None:
            tools += [search_memory, save_memory, forget_memory]
    for native_tool in tools:
        native_tool.handle_validation_error = validation_error
    return create_agent(
        model=model if model is not None else OllamaClient().chat_model(),
        tools=tools, middleware=[ShoppingMiddleware()],
        state_schema=AgentState, context_schema=AgentContext,
        checkpointer=checkpointer, store=store,
    )
