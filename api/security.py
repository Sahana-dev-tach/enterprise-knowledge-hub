"""
Password hashing and session tokens.
"""

import hashlib
import secrets

import bcrypt

from config.settings import PASSWORD_MIN_LENGTH, PASSWORD_MAX_BYTES


def validate_password_strength(password: str):
    """Raise ValueError if the password does not meet the rules."""

    if len(password) < PASSWORD_MIN_LENGTH:
        raise ValueError(
            f"Password must be at least {PASSWORD_MIN_LENGTH} characters long."
        )

    if len(password.encode("utf-8")) > PASSWORD_MAX_BYTES:
        raise ValueError(
            f"Password must be at most {PASSWORD_MAX_BYTES} bytes long."
        )

    if password.isalpha() or password.isdigit():
        raise ValueError("Password must mix letters with numbers or symbols.")


def hash_password(password: str) -> str:
    """Hash a password with bcrypt (salted, deliberately slow)."""

    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("ascii")


def verify_password(password: str, password_hash: str) -> bool:
    """Check a password against its bcrypt hash."""

    password_bytes = password.encode("utf-8")

    if len(password_bytes) > PASSWORD_MAX_BYTES:
        return False

    return bcrypt.checkpw(password_bytes, password_hash.encode("ascii"))


# Used when an email is unknown, so a failed login takes the same time
# whether or not the account exists (prevents finding valid emails).
DUMMY_PASSWORD_HASH = hash_password(secrets.token_urlsafe(16))


def generate_session_token() -> str:
    """Create a random, unguessable session token for the browser cookie."""

    return secrets.token_urlsafe(32)


def hash_session_token(token: str) -> str:
    """Hash a session token. Only the hash is stored in the database."""

    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def csrf_token_for_session(session_token: str) -> str:
    """
    CSRF token tied to a session. Only someone who holds the httpOnly
    session cookie can compute it, and other websites cannot read the
    CSRF cookie, so a forged cross-site request cannot include it.
    """

    return hashlib.sha256(f"csrf:{session_token}".encode("utf-8")).hexdigest()


def tokens_match(first: str | None, second: str | None) -> bool:
    """Compare two secrets in constant time."""

    return bool(first) and bool(second) and secrets.compare_digest(first, second)
