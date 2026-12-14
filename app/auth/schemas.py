# app/auth/schemas.py
from pydantic import BaseModel, EmailStr, Field
from datetime import datetime

class UserCreate(BaseModel):
    """
    Pydantic schema used to validate incoming registration request payloads.
    """
    email: EmailStr
    password: str = Field(
        ..., 
        min_length=8, 
        description="Password must be at least 8 characters long"
    )

class UserOut(BaseModel):
    """
    Pydantic schema used to sanitize and format outgoing API responses.
    Notice that the 'hashed_password' is NEVER included here!
    """
    id: int
    email: EmailStr
    is_active: bool
    created_at: datetime

    class Config:
        # Configures Pydantic to read properties from active SQLAlchemy ORM models
        from_attributes = True
