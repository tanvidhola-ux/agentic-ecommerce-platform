from fastapi import FastAPI
from app.core.config import settings

app = FastAPI(
    title=settings.PROJECT_NAME,
    openapi_url=f"{settings.API_V1_STR}/openapi.json"
)

@app.get("/")
async def root_test():
    return {
        "message": "Welcome to your Agentic E-commerce Backend!",
        "database_configured": "PostgreSQL (Async)",
        "docs_url": "/docs"
    }
