"""Best-effort catalog event handlers for incremental indexing."""
import logging
from typing import Any

from starlette.concurrency import run_in_threadpool
from app.core.events import event_bus
from app.ai.indexing import product_index

logger = logging.getLogger(__name__)

async def handle_product_upserted(payload: dict[str, Any]) -> None:
    try:
        await run_in_threadpool(lambda: product_index.get_index().upsert([payload]))
    except Exception:
        # Catalog write has already committed. Do not report it as failed.
        logger.exception("Product %s indexing failed; reconcile the index", payload.get("id"))


async def handle_product_deleted(payload: dict[str, Any]) -> None:
    try:
        await run_in_threadpool(lambda: product_index.get_index().delete(int(payload["id"])))
    except Exception:
        logger.exception("Product %s index deletion failed; reconcile the index", payload.get("id"))


def register_ai_subscribers() -> None:
    event_bus.subscribe("product_upserted", handle_product_upserted)
    event_bus.subscribe("product_deleted", handle_product_deleted)
