"""Compatibility entry point: prefer python -m scripts.reindex_products."""
import asyncio
from scripts.reindex_products import main

if __name__ == "__main__":
    asyncio.run(main())
