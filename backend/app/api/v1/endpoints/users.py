"""User management endpoints (admins only)."""
from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.deps import AdminUser, DBSession, DbId, Pagination
from app.core.security import hash_password
from app.enums import Role
from app.models import User
from app.schemas.user import UserCreate, UserOut, UserUpdate

router = APIRouter(prefix="/users", tags=["Users"])


def _get_user(db: DBSession, user_id: int) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Nutzer mit der ID {user_id} wurde nicht gefunden.",
        )
    return user


@router.get("", response_model=list[UserOut], summary="Nutzer auflisten (Admin)")
def list_users(db: DBSession, _user: AdminUser, pagination: Pagination) -> list[User]:
    limit, offset = pagination
    return list(
        db.scalars(select(User).order_by(User.id).limit(limit).offset(offset))
    )


@router.post(
    "",
    response_model=UserOut,
    status_code=status.HTTP_201_CREATED,
    summary="Nutzer anlegen (Admin)",
)
def create_user(payload: UserCreate, db: DBSession, _user: AdminUser) -> User:
    email = payload.email.strip().lower()
    if db.scalar(select(User).where(User.email == email)) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Es existiert bereits ein Nutzer mit dieser E-Mail-Adresse.",
        )
    user = User(
        email=email,
        name=payload.name,
        role=payload.role,
        password_hash=hash_password(payload.password),
        is_active=payload.is_active,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Es existiert bereits ein Nutzer mit dieser E-Mail-Adresse.",
        ) from None
    db.refresh(user)
    return user


@router.get("/{user_id}", response_model=UserOut, summary="Nutzer abrufen (Admin)")
def read_user(user_id: DbId, db: DBSession, _user: AdminUser) -> User:
    return _get_user(db, user_id)


@router.patch(
    "/{user_id}", response_model=UserOut, summary="Nutzer bearbeiten (Admin)"
)
def update_user(
    user_id: DbId, payload: UserUpdate, db: DBSession, current_user: AdminUser
) -> User:
    user = _get_user(db, user_id)
    data = payload.model_dump(exclude_unset=True)

    if "email" in data and data["email"] is not None:
        email = data["email"].strip().lower()
        other = db.scalar(select(User).where(User.email == email, User.id != user.id))
        if other is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Es existiert bereits ein Nutzer mit dieser E-Mail-Adresse.",
            )
        data["email"] = email

    # An admin must not lock themselves out.
    if user.id == current_user.id:
        if data.get("role") is not None and data["role"] != Role.ADMIN:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Du kannst deine eigene Admin-Rolle nicht entfernen.",
            )
        if data.get("is_active") is False:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Du kannst deinen eigenen Account nicht deaktivieren.",
            )

    if "password" in data:
        user.password_hash = hash_password(data.pop("password"))
        user.token_version += 1
    for field, value in data.items():
        setattr(user, field, value)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Es existiert bereits ein Nutzer mit dieser E-Mail-Adresse.",
        ) from None
    db.refresh(user)
    return user


@router.delete(
    "/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Nutzer löschen (Admin)",
)
def delete_user(user_id: DbId, db: DBSession, current_user: AdminUser) -> None:
    if user_id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Du kannst deinen eigenen Account nicht löschen.",
        )
    user = _get_user(db, user_id)
    db.delete(user)
    db.commit()
