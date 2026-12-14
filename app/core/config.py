# app/core/config.py
import os
from pathlib import Path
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
    
    # 2. Programmatically generate the absolute SQLite URL using .as_posix() (for Windows slash safety)
    DATABASE_URL: str = os.getenv(
        "DATABASE_URL", 
        f"sqlite+aiosqlite:///{DATABASE_FILE_PATH.as_posix()}"
    )

    GITHUB_CLIENT_ID: str = os.getenv("GITHUB_CLIENT_ID", "")
    GITHUB_CLIENT_SECRET: str = os.getenv("GITHUB_CLIENT_SECRET", "")
    GITHUB_CALLBACK_URL: str = os.getenv(
        "GITHUB_CALLBACK_URL",
        "http://127.0.0.1:8000/api/v1/auth/callback/github"
    )
    
    SECRET_KEY: str = os.getenv("SECRET_KEY", "super_secret_jwt_signing_key_change_in_production")
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60

    class Config:
        case_sensitive = True

settings = Settings()
