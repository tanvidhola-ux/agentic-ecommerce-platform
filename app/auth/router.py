# app/auth/router.py
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.core.database import get_db_session
from app.auth.models import User
from app.auth.schemas import UserCreate, UserOut
from app.auth.security import hash_password

# Create our router instance with a prefix and categorization tag for Swagger
router = APIRouter(prefix="/auth", tags=["Authentication"])

@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def register_user(
    user_data: UserCreate, 
    db: AsyncSession = Depends(get_db_session)
):
    """
    Exposes POST /api/v1/auth/register to register a new user.
    """
    # 1. Query the database to check if the email is already registered
    query = select(User).where(User.email == user_data.email)
    result = await db.execute(query)
    existing_user = result.scalars().first()
    
    # If a user with that email already exists, raise a 400 Bad Request exception
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email is already registered."
        )
    
    # 2. Hash the raw password safely
    secure_hash = hash_password(user_data.password)
    
    # 3. Instantiate our database model record
    new_user = User(
        email=user_data.email,
        hashed_password=secure_hash
    )
    
    # 4. Add the record to the database session
    db.add(new_user)
    
    # Note: Our database session generator (get_db_session) will automatically 
    # run session.commit() and save the user after this function successfully returns.
    return new_user
