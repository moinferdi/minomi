"""Tests for preview token helpers and separation from access tokens."""
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi.testclient import TestClient

from app.core import security
from app.core.config import get_settings
from app.core.security import (
    create_access_token,
    create_preview_token,
    decode_preview_token,
    decode_token,
)
from app.enums import Role


def _encode(payload: dict, *, secret: str | None = None) -> str:
    settings = get_settings()
    return jwt.encode(
        payload,
        secret if secret is not None else settings.secret_key,
        algorithm=settings.algorithm,
    )


def _now_payload(**extra) -> dict:
    now = datetime.now(timezone.utc)
    payload = {"iat": now, "exp": now + timedelta(minutes=5)}
    payload.update(extra)
    return payload


def test_preview_token_roundtrip() -> None:
    before = datetime.now(timezone.utc)
    token, expires_at = create_preview_token(42)
    after = datetime.now(timezone.utc)

    assert isinstance(token, str) and token
    assert expires_at.tzinfo is not None
    assert before + timedelta(minutes=14) <= expires_at
    assert expires_at <= after + timedelta(minutes=16)
    assert decode_preview_token(token) == 42

    payload = decode_token(token)
    assert payload["type"] == "preview"
    assert payload["page_id"] == 42
    assert "sub" not in payload


def test_preview_token_expiry_uses_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(security.settings, "preview_token_expire_minutes", 3)
    before = datetime.now(timezone.utc)
    token, expires_at = create_preview_token(7)
    after = datetime.now(timezone.utc)
    assert before + timedelta(minutes=2, seconds=50) <= expires_at
    assert expires_at <= after + timedelta(minutes=3, seconds=10)
    assert decode_preview_token(token) == 7


def test_preview_token_expired_raises() -> None:
    now = datetime.now(timezone.utc)
    token = _encode(
        {
            "type": "preview",
            "page_id": 1,
            "iat": now - timedelta(hours=2),
            "exp": now - timedelta(hours=1),
        }
    )
    with pytest.raises(jwt.ExpiredSignatureError):
        decode_preview_token(token)


def test_preview_token_wrong_type_and_access_token_rejected() -> None:
    access = create_access_token(5, Role.ADMIN)
    with pytest.raises(jwt.PyJWTError):
        decode_preview_token(access)

    wrong_type = _encode(_now_payload(type="access", page_id=1, sub="1"))
    with pytest.raises(jwt.InvalidTokenError):
        decode_preview_token(wrong_type)

    missing_type = _encode(_now_payload(page_id=1))
    with pytest.raises(jwt.InvalidTokenError):
        decode_preview_token(missing_type)


def test_access_token_still_works_and_has_no_preview_type() -> None:
    token = create_access_token(9, Role.EDITOR)
    payload = decode_token(token)
    assert payload["sub"] == "9"
    assert payload["role"] == "editor"
    assert "type" not in payload


@pytest.mark.parametrize(
    "page_id",
    [None, True, False, "1", 1.0, 0, -1, 2_147_483_648, [1]],
)
def test_preview_token_invalid_page_id(page_id) -> None:
    payload = _now_payload(type="preview")
    if page_id is not None:
        payload["page_id"] = page_id
    token = _encode(payload)
    with pytest.raises(jwt.PyJWTError):
        decode_preview_token(token)


def test_preview_token_max_page_id_allowed() -> None:
    token = _encode(_now_payload(type="preview", page_id=2_147_483_647))
    assert decode_preview_token(token) == 2_147_483_647


def test_preview_token_invalid_signature_and_malformed() -> None:
    token = _encode(_now_payload(type="preview", page_id=1), secret="other-secret")
    with pytest.raises(jwt.InvalidSignatureError):
        decode_preview_token(token)
    with pytest.raises(jwt.DecodeError):
        decode_preview_token("not-a-jwt")


def test_preview_token_is_not_accepted_as_bearer_access_token(
    client: TestClient,
) -> None:
    token, _ = create_preview_token(1)
    response = client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 401
