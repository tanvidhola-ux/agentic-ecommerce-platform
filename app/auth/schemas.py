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

# app/auth/schemas.py (Append to bottom)

class AddressCreate(BaseModel):
    """Schema validating incoming address creation."""
    full_name: str = Field(..., min_length=2, max_length=150)
    phone_number: str = Field(..., min_length=10, max_length=20)
    street_address: str = Field(..., min_length=5, max_length=255)
    city: str = Field(..., min_length=2, max_length=100)
    state: str = Field(..., min_length=2, max_length=100)
    postal_code: str = Field(..., min_length=6, max_length=6)
    country: str = Field("India", max_length=100)
    is_default: bool = False

class AddressOut(AddressCreate):
    """Schema outputting saved address details."""
    id: int
    created_at: datetime

    class Config:
        from_attributes = True
