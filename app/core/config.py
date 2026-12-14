import os
from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    PROJECT_NAME: str = "Agentic E-commerce Platform"
    API_V1_STR: str = "/api/v1"
    
    # PostgreSQL connection settings (asyncpg driver)
    DATABASE_URL: str = os.getenv(
        "DATABASE_URL", 
        "postgresql+asyncpg://postgres:postgres_secure_pass@localhost:5432/ecommerce_db"
    )
    
    SECRET_KEY: str = os.getenv("SECRET_KEY", "super_secret_jwt_signing_key_change_in_production")
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60

    class Config:
        case_sensitive = True

settings = Settings()
