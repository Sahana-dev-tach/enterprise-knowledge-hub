"""User administration (admins only)."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from api.dependencies import db_session, requires
from api.models import User
from api.schemas import CreateUserRequest, ResetPasswordRequest, UpdateUserRequest, UserOut
from api.services import user_service
from api.services.access_control import MANAGE_USERS

router = APIRouter(prefix="/users", tags=["users"])

admin_only = requires(MANAGE_USERS)


@router.get("", response_model=list[UserOut])
def list_users(db: Session = Depends(db_session), admin: User = Depends(admin_only)):
    return user_service.list_users(db, admin)


@router.post("", response_model=UserOut, status_code=201)
def create_user(body: CreateUserRequest, db: Session = Depends(db_session),
                admin: User = Depends(admin_only)):
    return user_service.create_user_as_admin(db, admin, **body.model_dump())


@router.patch("/{user_id}", response_model=UserOut)
def update_user(user_id: str, body: UpdateUserRequest, db: Session = Depends(db_session),
                admin: User = Depends(admin_only)):
    return user_service.update_user(db, admin, user_id, **body.model_dump(exclude_unset=True))


@router.post("/{user_id}/reset-password", status_code=204)
def reset_password(user_id: str, body: ResetPasswordRequest, db: Session = Depends(db_session),
                   admin: User = Depends(admin_only)):
    """Set a new password for a user and sign them out everywhere."""

    user_service.reset_password_as_admin(db, admin, user_id, body.new_password)
