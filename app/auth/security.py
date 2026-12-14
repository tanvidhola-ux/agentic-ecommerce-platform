# app/auth/security.py
from datetime import datetime, timedelta, timezone
from typing import Optional
from passlib.context import CryptContext
from jose import jwt, JWTError
from fastapi.security import OAuth2PasswordBearer

from app.core.config import settings

# This tells FastAPI: "We use OAuth2 Bearer tokens. The endpoint to get the token is /api/v1/auth/login"
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")


# 1. Initialize our password hashing context
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# --- PASSWORD HELPERS ---

def hash_password(password: str) -> str:
    """Generates a secure Bcrypt password hash."""
    return pwd_context.hash(password)

def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verifies a plain-text password against a stored Bcrypt hash."""
    return pwd_context.verify(plain_password, hashed_password)


# --- JWT TOKEN HELPERS ---

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    """
    Generates a cryptographically signed JWT Access Token.
    """
    to_encode = data.copy()
    
    # Define expiration time
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    
    # Add expiration claim ("exp") to the payload
    to_encode.update({"exp": int(expire.timestamp())})
    
    # Cryptographically sign and encode the token
    encoded_jwt = jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
    return encoded_jwt

def verify_access_token(token: str) -> Optional[dict]:
    """
    Verifies and decodes an incoming JWT token.
    Returns the decoded dictionary payload if valid, or None if invalid/expired.
    """
    try:
        # Decodes and automatically checks expiration ("exp")
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        username: str = payload.get("sub")
        if username is None:
            return None
        return payload
    except JWTError:
        return None
