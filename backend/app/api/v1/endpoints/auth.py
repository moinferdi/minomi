"""Authentication endpoints: login (JWT) and "who am I"."""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select

from app.api.deps import CurrentUser, DBSession
from app.core.rate_limit import limiter
from app.core.security import create_access_token, verify_password
from app.models import User
from app.schemas.auth import Token
from app.schemas.user import UserOut

router = APIRouter(prefix="/auth", tags=["Auth"])

#: A valid bcrypt hash (cost 12) used to equalise timing for unknown accounts.
_DUMMY_PASSWORD_HASH = (
    "$2b$12$DP6dFYVdVvC9EoJCmJ7iQO4.4MTq64QOBhKlvBTIlRegvdc3q.9WG"
)


# Brute-force protection for the CMS login (per client IP).
@router.post(
    "/login", response_model=Token, summary="Anmelden und Zugangs-Token erhalten"
)
@limiter.limit("5/minute")
def login(
    request: Request,
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
    db: DBSession,
) -> Token:
    """Login with e-mail (field ``username``) and password.

    Returns a JWT that is afterwards sent as ``Authorization: Bearer <token>``
    with requests to protected endpoints.
    """
    user = db.scalar(
        select(User).where(User.email == form_data.username.strip().lower())
    )
    # Always run a bcrypt check, even for unknown e-mail addresses, so the
    # response time does not reveal whether an account exists.
    password_hash = user.password_hash if user is not None else _DUMMY_PASSWORD_HASH
    password_ok = verify_password(form_data.password, password_hash)
    if user is None or not password_ok:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="E-Mail oder Passwort ist falsch.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Dieser Nutzer ist deaktiviert.",
        )
    return Token(access_token=create_access_token(user.id, user.role, user.token_version))


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Abmelden und Zugangs-Token widerrufen",
)
def logout(user: CurrentUser, db: DBSession) -> None:
    """Invalidate all tokens issued for the current user (including this one)."""
    user.token_version += 1
    db.commit()


@router.get("/me", response_model=UserOut, summary="Angemeldeten Nutzer abfragen")
def read_me(user: CurrentUser) -> User:
    """Returns the data of the currently logged-in user."""
    return user
