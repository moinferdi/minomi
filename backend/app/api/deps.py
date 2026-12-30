"""Reusable FastAPI dependencies.

- ``DBSession``: database session per request
- ``CurrentUser``: the user authenticated via JWT
- ``AdminUser`` / ``EditorUser``: role checks
- ``Pagination``: limit/offset for list endpoints
"""
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, Path, Query, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.core.security import decode_token
from app.enums import Role
from app.models import User

settings = get_settings()

# tokenUrl points to the login endpoint so that Swagger UI ("Authorize"
# button) can drive the login flow directly.
oauth2_scheme = OAuth2PasswordBearer(tokenUrl=f"{settings.api_v1_prefix}/auth/login")

DBSession = Annotated[Session, Depends(get_db)]

#: Database IDs are PostgreSQL ``integer`` (int4) values. Bounding path params
#: avoids psycopg ``NumericValueOutOfRange`` errors (500) for huge integers.
DbId = Annotated[int, Path(ge=1, le=2_147_483_647)]


def get_current_user(
    token: Annotated[str, Depends(oauth2_scheme)],
    db: DBSession,
) -> User:
    """Load the user authenticated by the bearer token."""
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Ungültige oder abgelaufene Anmeldung.",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = decode_token(token)
        # PyJWT validates that "sub" is a string; int() still rejects non-numeric subjects.
        user_id = int(payload["sub"])
        token_version = payload.get("ver", 0)
        if (
            not isinstance(token_version, int)
            or isinstance(token_version, bool)
            or token_version < 0
        ):
            raise ValueError("invalid token version")
    except (jwt.PyJWTError, KeyError, ValueError):
        raise credentials_exception from None
    if not 1 <= user_id <= 2_147_483_647:
        raise credentials_exception

    user = db.get(User, user_id)
    if (
        user is None
        or not user.is_active
        or token_version != user.token_version
    ):
        raise credentials_exception
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_role(*roles: Role):
    """Create a dependency that checks the logged-in user's role."""

    def checker(user: CurrentUser) -> User:
        if user.role not in roles:
            allowed = ", ".join(r.value for r in roles)
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Diese Aktion ist nur für folgende Rollen erlaubt: {allowed}.",
            )
        return user

    return checker


#: Admins only (schema definitions and user management)
AdminUser = Annotated[User, Depends(require_role(Role.ADMIN))]

#: Admins and editors (all content)
EditorUser = Annotated[User, Depends(require_role(Role.ADMIN, Role.EDITOR))]


def paginate(
    limit: Annotated[
        int, Query(ge=1, le=100, description="Maximale Anzahl an Einträgen")
    ] = 50,
    offset: Annotated[
        int,
        Query(
            ge=0,
            le=2_147_483_647,
            description="Anzahl der zu überspringenden Einträge",
        ),
    ] = 0,
) -> tuple[int, int]:
    """Limit/offset pagination for list endpoints."""
    return limit, offset


Pagination = Annotated[tuple[int, int], Depends(paginate)]
