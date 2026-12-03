"""Login, logout and the current user."""

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from api.dependencies import db_session, current_user
from api.models import User
from api.schemas import ChangePasswordRequest, LoginRequest, LoginResponse, UserOut
from api.security import csrf_token_for_session
from api.services import auth_service
from api.services.user_service import user_to_dict
from config.settings import (
    SESSION_COOKIE_NAME,
    CSRF_COOKIE_NAME,
    COOKIE_SECURE,
    SESSION_TTL_HOURS
)

router = APIRouter(prefix="/auth", tags=["auth"])


def set_auth_cookies(response: Response, session_token: str) -> str:
    """Set the session cookie (httpOnly) and the CSRF cookie. Returns the CSRF token."""

    csrf_token = csrf_token_for_session(session_token)
    max_age = SESSION_TTL_HOURS * 3600

    response.set_cookie(
        SESSION_COOKIE_NAME, session_token, max_age=max_age,
        httponly=True, secure=COOKIE_SECURE, samesite="lax", path="/"
    )
    response.set_cookie(
        CSRF_COOKIE_NAME, csrf_token, max_age=max_age,
        httponly=False, secure=COOKIE_SECURE, samesite="lax", path="/"
    )

    return csrf_token


@router.post("/login", response_model=LoginResponse)
def login(body: LoginRequest, response: Response, db: Session = Depends(db_session)):
    user, session_token = auth_service.login(db, body.email, body.password)
    csrf_token = set_auth_cookies(response, session_token)

    return {"user": user_to_dict(user), "csrf_token": csrf_token}


@router.post("/logout", status_code=204)
def logout(
    request: Request,
    response: Response,
    db: Session = Depends(db_session),
    user: User = Depends(current_user)
):
    auth_service.logout(db, request.cookies.get(SESSION_COOKIE_NAME))

    response.delete_cookie(SESSION_COOKIE_NAME, path="/")
    response.delete_cookie(CSRF_COOKIE_NAME, path="/")


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(current_user)):
    return user_to_dict(user)


@router.post("/change-password", status_code=204)
def change_password(
    body: ChangePasswordRequest,
    request: Request,
    db: Session = Depends(db_session),
    user: User = Depends(current_user)
):
    """Change your own password. Other devices are signed out."""

    auth_service.change_password(
        db, user, body.current_password, body.new_password,
        current_session_token=request.cookies.get(SESSION_COOKIE_NAME)
    )
