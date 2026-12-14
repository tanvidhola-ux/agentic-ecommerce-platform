# app/auth/security.py
from passlib.context import CryptContext

# Set up Passlib to use the bcrypt algorithm under the hood
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

def hash_password(password: str) -> str:
    """
    Takes a plain-text password, automatically generates a random salt,
    and returns a secure Bcrypt hash.
    """
    return pwd_context.hash(password)

def verify_password(plain_password: str, hashed_password: str) -> bool:
    """
    Verifies a login attempt by hashing the incoming plain-text password
    and comparing it to the stored hash in the database.
    """
    return pwd_context.verify(plain_password, hashed_password)
