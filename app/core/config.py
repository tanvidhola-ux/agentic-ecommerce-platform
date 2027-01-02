# app/core/config.py
import os
from pathlib import Path
from typing import Literal
from pydantic import Field
from pydantic_settings import BaseSettings

# 1. Dynamically locate your project's root folder at runtime
# __file__ is the path to config.py. 
# .parent goes to core/, .parent.parent goes to app/, .parent.parent.parent goes to ecommerce-platform/
BASE_DIR = Path(__file__).resolve().parent.parent.parent

# Define the absolute path of your local SQLite database file
DATABASE_FILE_PATH = BASE_DIR / "local_store.db"
class Settings(BaseSettings):
    PROJECT_NAME: str = "Agentic E-commerce Platform"
    API_V1_STR: str = "/api/v1"
    COOKIE_SECURE: bool = False

    EMBEDDING_MODEL: str = "sentence-transformers/all-MiniLM-L6-v2"
    RERANKER_MODEL: str = "cross-encoder/ms-marco-MiniLM-L6-v2"
    QDRANT_COLLECTION: str = "ecommerce_products_v2"
    QDRANT_KNOWLEDGE_COLLECTION: str = "ecommerce_knowledge_v1"
    QDRANT_MEMORY_COLLECTION: str = "ecommerce_user_memories_v1"
    PRODUCT_RAG_USE_RERANKER: bool = False

    DOCUMENT_RAG_USE_RERANKER: bool = True
    DOCUMENT_RAG_RETRIEVAL_MODE: Literal["auto", "direct", "decomposition", "multi_query", "hyde"] = "auto"
    # Optional direct-search fallback. Calibrate on labeled data before setting.
    DOCUMENT_RAG_MULTI_QUERY_MIN_SCORE: float | None = Field(
        default=None, ge=-1, le=1, allow_inf_nan=False
    )
    # Quality checks are enabled; disable individually for a faster baseline.
    DOCUMENT_RAG_USE_EVIDENCE_EVALUATOR: bool = True
    DOCUMENT_RAG_USE_ANSWER_VERIFIER: bool = True
    JUDGE_MODEL: str | None = None  # Reuse OLLAMA_MODEL when unset
    OLLAMA_TIMEOUT_SECONDS: float = Field(default=300, gt=0, allow_inf_nan=False)
    QDRANT_PATH: str = str(BASE_DIR / "qdrant_data_v2")
    QDRANT_URL: str = ""
    AGENT_CHECKPOINT_PATH: str = str(BASE_DIR / "agent_checkpoints.sqlite")
    AGENT_MEMORY_EMBEDDING_DIM: int = Field(default=384, gt=0)
    AGENT_HISTORY_TURNS: int = Field(default=5, ge=0, le=20)
    OLLAMA_URL: str = "http://localhost:11434"
    OLLAMA_MODEL: str = "qwen2.5:7b"
    
    # 2. Programmatically generate the absolute SQLite URL using .as_posix() (for Windows slash safety)
    DATABASE_URL: str = os.getenv(
        "DATABASE_URL", 
        f"sqlite+aiosqlite:///{DATABASE_FILE_PATH.as_posix()}"
    )

    
    SECRET_KEY: str = os.getenv("SECRET_KEY", "super_secret_jwt_signing_key_change_in_production")
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60

    class Config:
        case_sensitive = True

settings = Settings()
