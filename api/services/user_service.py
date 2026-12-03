"""
User administration for admins.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.errors import InvalidInputError, NotFoundError
from api.models import User
from api.services.access_control import (
    ROLE_PERMISSIONS,
    MANAGE_USERS,
    require_permission,
    user_access_tags
)
from api.services.auth_service import (
    create_user,
    clean_access_tags,
    end_all_sessions,
    reset_password
)
from config.settings import USER_ROLES


def user_to_dict(user: User) -> dict:
    """User details safe to send to the browser (no password hash)."""

    return {
        "id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role,
        "access_tags": user_access_tags(user),
        "permissions": sorted(ROLE_PERMISSIONS.get(user.role, set())),
        "is_active": user.is_active,
        "last_login_at": user.last_login_at,
        "created_at": user.created_at,
    }


def list_users(db: Session, admin: User) -> list[dict]:
    require_permission(admin, MANAGE_USERS)

    return [user_to_dict(u) for u in db.scalars(select(User).order_by(User.email))]


def create_user_as_admin(db: Session, admin: User, **fields) -> dict:
    require_permission(admin, MANAGE_USERS)

    return user_to_dict(create_user(db, **fields))


def update_user(
    db: Session,
    admin: User,
    user_id: str,
    role: str | None = None,
    access_tags: list[str] | None = None,
    is_active: bool | None = None,
    full_name: str | None = None
) -> dict:
    """
    Change a user's role, access tags, status or name.
    Changing role, tags or status logs the user out everywhere, so the
    new permissions apply immediately.
    """

    require_permission(admin, MANAGE_USERS)

    user = db.get(User, user_id)

    if user is None:
        raise NotFoundError("User not found.")

    if user.id == admin.id and (role not in (None, admin.role) or is_active is False):
        raise InvalidInputError("You cannot change your own role or disable your own account.")

    permissions_changed = False

    if role is not None and role != user.role:
        if role not in USER_ROLES:
            raise InvalidInputError(f"Role must be one of {list(USER_ROLES)}.")
        user.role = role
        permissions_changed = True

    if access_tags is not None:
        tags = clean_access_tags(access_tags)
        if tags != user_access_tags(user):
            user.access_tags = tags
            permissions_changed = True

    if is_active is not None and is_active != user.is_active:
        user.is_active = is_active
        permissions_changed = True

    if full_name is not None:
        if not full_name.strip():
            raise InvalidInputError("Full name is required.")
        user.full_name = full_name.strip()

    if permissions_changed and user.id != admin.id:
        end_all_sessions(db, user)

    return user_to_dict(user)


def reset_password_as_admin(db: Session, admin: User, user_id: str, new_password: str):
    """
    Set a new password for another user (e.g. when they forgot it).
    Admins change their own password on the profile page instead,
    which requires the current password.
    """

    require_permission(admin, MANAGE_USERS)

    user = db.get(User, user_id)

    if user is None:
        raise NotFoundError("User not found.")

    if user.id == admin.id:
        raise InvalidInputError("Use 'Change password' on your profile to change your own password.")

    reset_password(db, user, new_password)
