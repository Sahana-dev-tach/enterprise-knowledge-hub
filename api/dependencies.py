"""
Reusable FastAPI dependencies: database session, logged-in user,
CSRF protection and role checks.
"""

from typing import Iterator

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from api.database import get_db
from api.errors import PermissionDeniedError
from api.models import User
from api.security import csrf_token_for_session, tokens_match
from api.services.access_control import require_permission
from api.services.auth_service import get_user_for_session
from config.settings import SESSION_COOKIE_NAME, CSRF_HEADER_NAME

# Requests that only read data do not need a CSRF token.
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def db_session() -> Iterator[Session]:
    """One database session per request; committed if the request succeeds."""

    with get_db() as db:
        yield db


def verify_csrf(request: Request):
    """
    Reject state-changing requests that do not carry the CSRF token
    belonging to the session cookie (protects against other websites
    submitting requests with the user's cookies).
    """

    if request.method in SAFE_METHODS:
        return

    session_token = request.cookies.get(SESSION_COOKIE_NAME)

    if not session_token:
        return  # not logged in: current_user rejects the request anyway

    expected = csrf_token_for_session(session_token)

    if not tokens_match(request.headers.get(CSRF_HEADER_NAME), expected):
        raise PermissionDeniedError("Missing or invalid CSRF token. Please refresh the page.")


def current_user(
    request: Request,
    db: Session = Depends(db_session),
    _csrf: None = Depends(verify_csrf)
) -> User:
    """The logged-in user, from the session cookie (401 if not logged in)."""

    return get_user_for_session(db, request.cookies.get(SESSION_COOKIE_NAME))


def requires(action: str):
    """Dependency that checks the user's role allows `action`."""

    def check(user: User = Depends(current_user)) -> User:
        require_permission(user, action)
        return user

    return check
