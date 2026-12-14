# app/auth/models.py
from sqlalchemy import String, Boolean, DateTime, ForeignKey, Integer
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func
from app.core.database import Base
import datetime
from typing import List

class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    # 🌟 NEW Dual-Token Relationship:
    # Links each User to their active session refresh tokens (1:N)
    # cascade="all, delete-orphan" ensures if a user is deleted, all their login sessions are destroyed too!
    refresh_tokens: Mapped[List["UserRefreshToken"]] = relationship(
        "UserRefreshToken", 
        back_populates="user", 
        cascade="all, delete-orphan"
    )

class UserRefreshToken(Base):
    __tablename__ = "user_refresh_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    
    # 🌟 Secure Token Hashing:
    # We NEVER store the raw Refresh Token string in the database! 
    # If our database is ever hacked/dumped, the stolen hashes are useless to a hacker.
    token_hash: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    
    # Expiration tracker (usually 7 days)
    expires_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    
    # Allows us to black-list/revoke a session instantly on the server-side
    is_revoked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    # Foreign Key linking this token back to a physical user ID
    user_id: Mapped[int] = mapped_column(
        Integer, 
        ForeignKey("users.id", ondelete="CASCADE"), 
        nullable=False
    )

    # Virtual relationship back to the parent User
    user: Mapped["User"] = relationship("User", back_populates="refresh_tokens")
