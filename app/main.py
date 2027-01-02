# app/main.py
from contextlib import asynccontextmanager
from fastapi import FastAPI
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from app.ai.agent.graph import build_agent_graph
from app.ai.memory.semantic_store import open_memory_store
from app.core.config import settings
# Import these modules so their strategy registration decorators run at startup.
from app.discounts import strategies as _discount_strategies
from app.payments import strategies as _payment_strategies
from app.auth.router import router as auth_router
from app.ai.router import router as ai_router
from app.ai.indexing.subscribers import register_ai_subscribers
from app.ai.indexing.product_index import close_indexes
from app.catalog.router import router as catalog_router
from app.orders.router import router as orders_router
from app.discounts.router import router as discounts_router
from app.notifications.subscribers import register_notification_subscribers

register_notification_subscribers()
register_ai_subscribers()

@asynccontextmanager
async def lifespan(app: FastAPI):
    async with (
        AsyncSqliteSaver.from_conn_string(settings.AGENT_CHECKPOINT_PATH) as saver,
        open_memory_store(settings.AGENT_CHECKPOINT_PATH) as store,
    ):
        await saver.setup()
        await store.setup()
        app.state.agent_graph = build_agent_graph(saver, store=store)
        try:
            yield
        finally:
            close_indexes()


app = FastAPI(
    title=settings.PROJECT_NAME,
    lifespan=lifespan,
    openapi_url=f"{settings.API_V1_STR}/openapi.json"
)

# Register our authentication router under our standard API prefix (/api/v1)
app.include_router(auth_router, prefix=settings.API_V1_STR)
app.include_router(catalog_router, prefix=settings.API_V1_STR)
app.include_router(orders_router, prefix=settings.API_V1_STR)
app.include_router(discounts_router, prefix=settings.API_V1_STR)
app.include_router(ai_router, prefix=settings.API_V1_STR)


@app.get("/")
async def root_test():
    return {
        "message": "Welcome to your Agentic E-commerce Backend!",
        "database_configured": "PostgreSQL (Async) / SQLite Fallback",
        "docs_url": "/docs"
    }
