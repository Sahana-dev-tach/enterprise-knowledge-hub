"""
User accounts, login and server-side sessions.

A session token is a random string held by the browser in an httpOnly
cookie. Only its SHA-256 hash is stored, together with an expiry time.
Logging out deletes the session, so the token stops working at once.
"""

import logging
from datetime import timedelta

from sqlalchemy import select, delete
from sqlalchemy.orm import Session

from config.settings import (
    USER_ROLES,
    VALID_ACCESS_TAGS,
    SESSION_TTL_HOURS,
    MAX_FAILED_LOGINS,
    LOCKOUT_MINUTES
)
from api.database import utc_now, as_utc
from api.errors import AuthenticationError, InvalidInputError
from api.models import User, UserSession
from api.security import (
    validate_password_strength,
    hash_password,
    verify_password,
    DUMMY_PASSWORD_HASH,
    generate_session_token,
    hash_session_token
)

logger = logging.getLogger(__name__)

# Same message for every login failure, so attackers cannot tell
# whether an email exists, the password was wrong or the account is locked.
LOGIN_FAILED_MESSAGE = "Invalid email or password."


# --------------------------------
# USER ACCOUNTS
# --------------------------------

def normalise_email(email: str) -> str:
    return (email or "").strip().lower()


def clean_access_tags(access_tags: list[str]) -> list[str]:
    """Validate access tags and return them sorted and de-duplicated."""

    tags = sorted({(tag or "").strip().lower() for tag in access_tags or []})

    if not tags:
        raise InvalidInputError("At least one access tag is required.")

    invalid = set(tags) - VALID_ACCESS_TAGS

    if invalid:
        raise InvalidInputError(f"Invalid access tags: {sorted(invalid)}")

    return tags


def create_user(
    db: Session,
    email: str,
    password: str,
    full_name: str,
    role: str,
    access_tags: list[str]
) -> User:
    """Create a user account after validating every field."""

    email = normalise_email(email)

    if "@" not in email or len(email) > 255:
        raise InvalidInputError("A valid email address is required.")

    if role not in USER_ROLES:
        raise InvalidInputError(f"Role must be one of {list(USER_ROLES)}.")

    if not (full_name or "").strip():
        raise InvalidInputError("Full name is required.")

    if db.scalar(select(User).where(User.email == email)):
        raise InvalidInputError("A user with this email already exists.")

    user = User(
        email=email,
        full_name=full_name.strip(),
        password_hash=_new_password_hash(password),
        role=role,
        access_tags=clean_access_tags(access_tags)
    )

    db.add(user)
    db.flush()

    logger.info("User created: %s (%s)", email, role)

    return user


def deactivate_user(db: Session, user: User):
    """Disable an account and end all of its sessions immediately."""

    user.is_active = False
    end_all_sessions(db, user)


def _new_password_hash(password: str) -> str:
    try:
        validate_password_strength(password)
    except ValueError as error:
        raise InvalidInputError(str(error)) from error

    return hash_password(password)


def change_password(
    db: Session,
    user: User,
    current_password: str,
    new_password: str,
    current_session_token: str | None = None
):
    """
    Let a user change their own password. The current password must be
    given. All other sessions (e.g. on other devices) are ended; the
    session making the change stays logged in.
    """

    # InvalidInputError (not AuthenticationError), so a typo does not
    # log the user out of the page they are on.
    if not verify_password(current_password or "", user.password_hash):
        raise InvalidInputError("Your current password is incorrect.")

    if current_password == new_password:
        raise InvalidInputError("The new password must be different from the current one.")

    user.password_hash = _new_password_hash(new_password)

    other_sessions = delete(UserSession).where(UserSession.user_id == user.id)

    if current_session_token:
        other_sessions = other_sessions.where(
            UserSession.token_hash != hash_session_token(current_session_token)
        )

    db.execute(other_sessions)

    logger.info("Password changed by user %s", user.email)


def reset_password(db: Session, user: User, new_password: str):
    """
    Set a new password for a user (administrator action). Ends all of the
    user's sessions and clears any lockout.
    """

    user.password_hash = _new_password_hash(new_password)
    user.failed_login_count = 0
    user.locked_until = None

    end_all_sessions(db, user)

    logger.info("Password reset for user %s", user.email)


# --------------------------------
# LOGIN AND SESSIONS
# --------------------------------

def authenticate(db: Session, email: str, password: str) -> User:
    """
    Check an email and password. Returns the user, or raises
    AuthenticationError with a generic message.

    Accounts are locked for LOCKOUT_MINUTES after MAX_FAILED_LOGINS
    failed attempts, to slow down password guessing.
    """

    user = db.scalar(select(User).where(User.email == normalise_email(email)))

    if user is None:
        # Spend the same time as a real check (see DUMMY_PASSWORD_HASH).
        verify_password(password or "", DUMMY_PASSWORD_HASH)
        raise AuthenticationError(LOGIN_FAILED_MESSAGE)

    now = utc_now()
    locked_until = as_utc(user.locked_until)

    if locked_until and locked_until > now:
        verify_password(password or "", DUMMY_PASSWORD_HASH)
        logger.warning("Login attempt on locked account: %s", user.email)
        raise AuthenticationError(LOGIN_FAILED_MESSAGE)

    if not verify_password(password or "", user.password_hash) or not user.is_active:

        user.failed_login_count += 1

        if user.failed_login_count >= MAX_FAILED_LOGINS:
            user.locked_until = now + timedelta(minutes=LOCKOUT_MINUTES)
            user.failed_login_count = 0
            logger.warning("Account locked after failed logins: %s", user.email)

        # Save the failed attempt now: raising the error below
        # rolls back anything that is not yet committed.
        db.commit()

        raise AuthenticationError(LOGIN_FAILED_MESSAGE)

    user.failed_login_count = 0
    user.locked_until = None
    user.last_login_at = now

    return user


def create_session(db: Session, user: User) -> str:
    """
    Start a session for a logged-in user.
    Returns the token to put in the browser cookie.
    """

    token = generate_session_token()

    db.add(UserSession(
        token_hash=hash_session_token(token),
        user_id=user.id,
        expires_at=utc_now() + timedelta(hours=SESSION_TTL_HOURS)
    ))
    db.flush()

    return token


def login(db: Session, email: str, password: str) -> tuple[User, str]:
    """Authenticate and start a session. Returns (user, session token)."""

    user = authenticate(db, email, password)

    return user, create_session(db, user)


def get_user_for_session(db: Session, token: str | None) -> User:
    """
    Return the active user that owns a session token, or raise
    AuthenticationError if the token is missing, unknown or expired.
    """

    if not token:
        raise AuthenticationError("Not logged in.")

    session = db.get(UserSession, hash_session_token(token))

    if session is None:
        raise AuthenticationError("Session not found. Please log in again.")

    if as_utc(session.expires_at) <= utc_now():
        db.delete(session)
        db.commit()  # keep the deletion despite the error below
        raise AuthenticationError("Session expired. Please log in again.")

    if not session.user.is_active:
        raise AuthenticationError("Account is disabled.")

    return session.user


def logout(db: Session, token: str | None):
    """End a session. Unknown tokens are ignored."""

    if token:
        db.execute(
            delete(UserSession).where(UserSession.token_hash == hash_session_token(token))
        )


def end_all_sessions(db: Session, user: User):
    """Log a user out everywhere (e.g. after a password change or deactivation)."""

    db.execute(delete(UserSession).where(UserSession.user_id == user.id))


def delete_expired_sessions(db: Session) -> int:
    """Remove expired sessions. Returns how many were deleted."""

    result = db.execute(delete(UserSession).where(UserSession.expires_at <= utc_now()))

    return result.rowcount or 0
