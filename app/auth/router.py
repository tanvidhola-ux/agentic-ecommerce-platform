# app/auth/router.py
from typing import List

from ast import List

from fastapi import APIRouter, Depends, HTTPException, status, Response, Request
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from datetime import datetime, timedelta, timezone
import hashlib

from app.core.database import get_db_session
from app.auth.models import User, UserAddress, UserRefreshToken
from app.auth.schemas import AddressCreate, AddressOut, UserCreate, UserOut
from app.auth.security import hash_password, verify_password, create_access_token , oauth2_scheme, verify_access_token

router = APIRouter(prefix="/auth", tags=["Authentication"])

# Helper function to generate a SHA-256 hash of a token string 
# before saving it to the database (Infosec Best Practice)
def hash_token_string(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()

# --- REGISTER USER ---
@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def register_user(
    user_data: UserCreate, 
    db: AsyncSession = Depends(get_db_session)
):
    """Registers a new user in the database."""
    query = select(User).where(User.email == user_data.email)
    result = await db.execute(query)
    existing_user = result.scalars().first()
    
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email is already registered."
        )
    
    secure_hash = hash_password(user_data.password)
    new_user = User(email=user_data.email, hashed_password=secure_hash)
    
    db.add(new_user)
    await db.commit()
    await db.refresh(new_user)
    return new_user

# --- 🌟 ENTERPRISE LOGIN & SECURE COOKIE ---
@router.post("/login")
async def login_for_access_token(
    response: Response,  # Inject FastAPI Response to set secure cookies
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: AsyncSession = Depends(get_db_session)
):
    """
    Authenticates a user.
    1. Returns a short-lived 10-minute Access Token in the JSON body.
    2. Sets a long-lived 7-day Refresh Token inside a secure, HttpOnly cookie.
    """
    # 1. Look up user by email
    query = select(User).where(User.email == form_data.username)
    result = await db.execute(query)
    user = result.scalars().first()
    
    # 2. Verify credentials
    if not user or not verify_password(form_data.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    # 3. Create a short-lived 10-minute Access Token
    access_token_expires = timedelta(minutes=10)
    access_token = create_access_token(
        data={"sub": user.email}, 
        expires_delta=access_token_expires
    )
    
    # 4. Create a long-lived 7-day Refresh Token string
    refresh_token_expires = timedelta(days=7)
    refresh_token = create_access_token(
        data={"sub": user.email, "type": "refresh"}, 
        expires_delta=refresh_token_expires
    )
    
    # 5. Hash the Refresh Token and save it to the database
    hashed_refresh = hash_token_string(refresh_token)
    db_refresh_token = UserRefreshToken(
        token_hash=hashed_refresh,
        expires_at=datetime.now(timezone.utc) + refresh_token_expires,
        user_id=user.id
    )
    db.add(db_refresh_token)
    await db.commit()
    
    # 6. Set the Refresh Token inside a secure HttpOnly Cookie
    # This prevents JavaScript from reading the cookie, making it 100% immune to XSS attacks.
    response.set_cookie(
        key="refresh_token",
        value=refresh_token,
        httponly=True,  # 🌟 SECURITY LOCK: JavaScript is completely banned from reading this cookie!
        secure=False,   # Set to True in production (requires HTTPS)
        samesite="lax", # Protects against CSRF attacks
        max_age=7 * 24 * 60 * 60, # 7 days in seconds
        path="/api/v1/auth/refresh" # Only send this cookie during refresh requests!
    )
    
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "expires_in": 10 * 60  # 10 minutes in seconds
    }

# --- 🌟 SILENT REFRESH ROUTE ---
@router.post("/refresh")
async def refresh_access_token(
    request: Request,    # Inject request to read cookies
    response: Response,
    db: AsyncSession = Depends(get_db_session)
):
    """
    Reads the Refresh Token from the secure HttpOnly cookie.
    Verifies it against the database, and returns a fresh 10-minute Access Token.
    """
    # 1. Grab the refresh token from the request cookies
    refresh_token = request.cookies.get("refresh_token")
    if not refresh_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token missing. Please log in again."
        )
        
    # 2. Hash the incoming token to match our database storage
    hashed_incoming = hash_token_string(refresh_token)
    
    # 3. Query the database to find this active token record
    query = select(UserRefreshToken).where(
        UserRefreshToken.token_hash == hashed_incoming,
        UserRefreshToken.is_revoked == False,
        UserRefreshToken.expires_at > datetime.now(timezone.utc)
    )
    result = await db.execute(query)
    db_token = result.scalars().first()
    
    if not db_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session. Please log in again."
        )
        
    # 4. Load the user owning this token
    user_query = select(User).where(User.id == db_token.user_id)
    user_result = await db.execute(user_query)
    user = user_result.scalars().first()
    
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account is disabled."
        )
        
    # 5. Generate a fresh 10-minute Access Token
    new_access_token = create_access_token(
        data={"sub": user.email},
        expires_delta=timedelta(minutes=10)
    )
    
    return {
        "access_token": new_access_token,
        "token_type": "bearer",
        "expires_in": 10 * 60
    }

@router.get("/me", response_model=UserOut)
async def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db_session)
):
    """
    Exposes GET /api/v1/auth/me (A Protected Room!).
    It requires a valid keycard (token) passed from our padlock.
    """
    # 1. Decode and verify the token using our security helper
    payload = verify_access_token(token)
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token. Please log in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # 2. Extract the user email ("sub") from the verified payload
    email = payload.get("sub")

    # 3. Query the database to find this active user
    query = select(User).where(User.email == email)
    result = await db.execute(query)
    user = result.scalars().first()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found."
        )

    return user

@router.post("/addresses", response_model=AddressOut, status_code=status.HTTP_201_CREATED)
async def add_shipping_address(
    address_data: AddressCreate,
    user: User = Depends(get_current_user),  # Reads token from padlock!
    db: AsyncSession = Depends(get_db_session)
):
    """
    Adds a new shipping address to the authenticated user's address book.
    If is_default is True, it automatically un-marks all other addresses as default.
    """
    # 1. If this address is set as default, set all existing addresses to False
    if address_data.is_default:
        existing_addresses_query = select(UserAddress).where(UserAddress.user_id == user.id)
        existing_res = await db.execute(existing_addresses_query)
        for addr in existing_res.scalars().all():
            addr.is_default = False

    # 2. Instantiate and save the new address
    new_address = UserAddress(
        full_name=address_data.full_name,
        phone_number=address_data.phone_number,
        street_address=address_data.street_address,
        city=address_data.city,
        state=address_data.state,
        postal_code=address_data.postal_code,
        country=address_data.country,
        is_default=address_data.is_default,
        user_id=user.id
    )
    db.add(new_address)
    await db.commit()
    await db.refresh(new_address)
    return new_address

@router.get("/addresses", response_model=list[AddressOut])
async def list_shipping_addresses(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session)
):
    """
    Lists all saved delivery addresses for the authenticated user.
    """
    query = select(UserAddress).where(UserAddress.user_id == user.id)
    result = await db.execute(query)
    return result.scalars().all()