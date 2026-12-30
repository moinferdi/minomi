"""Password hashing (bcrypt) and JWT creation/verification."""
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt

from app.core.config import get_settings
from app.enums import Role

settings = get_settings()


def hash_password(password: str) -> str:
    """Hash a plaintext password with bcrypt."""
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """Check a plaintext password against a bcrypt hash."""
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(user_id: int, role: Role, token_version: int = 0) -> str:
    """Create a signed JWT containing the user id, role, token version and expiry."""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),  # "subject": id of the user
        "role": role.value,
        "ver": token_version,
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_expire_minutes),
    }
    return jwt.encode(payload, settings.secret_key, algorithm=settings.algorithm)


def decode_token(token: str) -> dict:
    """Decode a JWT. Raises jwt.PyJWTError for invalid/expired tokens."""
    return jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])


def create_preview_token(page_id: int) -> tuple[str, datetime]:
    """Create a short-lived preview JWT for one page.

    Returns ``(token, expires_at)`` where ``expires_at`` is a UTC datetime.
    The payload carries ``type="preview"`` and ``page_id`` (no ``sub``), so a
    preview token can never be used as an access token.
    """
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=settings.preview_token_expire_minutes)
    payload = {
        "type": "preview",
        "page_id": page_id,
        "iat": now,
        "exp": expires_at,
    }
    token = jwt.encode(payload, settings.secret_key, algorithm=settings.algorithm)
    return token, expires_at


def decode_preview_token(token: str) -> int:
    """Decode a preview JWT and return its page id.

    Raises ``jwt.PyJWTError`` for invalid/expired/malformed tokens, tokens of a
    different type (e.g. access tokens) and invalid page ids (validation
    failures raise ``jwt.InvalidTokenError``, a ``jwt.PyJWTError`` subclass).
    """
    payload = jwt.decode(
        token,
        settings.secret_key,
        algorithms=[settings.algorithm],
        options={"require": ["exp", "iat"]},
    )
    if payload.get("type") != "preview":
        raise jwt.InvalidTokenError("Ungültiges Token.")
    page_id = payload.get("page_id")
    if (
        not isinstance(page_id, int)
        or isinstance(page_id, bool)
        or not 1 <= page_id <= 2_147_483_647
    ):
        raise jwt.InvalidTokenError("Ungültige Seiten-ID.")
    return page_id
