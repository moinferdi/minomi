"""Regression tests for the 2026-12-30 security review findings."""
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app import initial_data
from app.core.config import (
    DEFAULT_ADMIN_PASSWORD,
    DEFAULT_SECRET_KEY,
    InsecureConfigurationError,
    Settings,
    get_settings,
    validate_production_config,
)
from app.core.security import create_access_token
from app.enums import Role
from app.models import User
from tests.conftest import login_headers


# --- Finding 1: placeholder secret / default admin password ------------------
@pytest.mark.parametrize("secret", [DEFAULT_SECRET_KEY, "", "too-short", "x" * 31])
def test_insecure_secret_key_is_rejected(secret: str) -> None:
    with pytest.raises(InsecureConfigurationError) as exc_info:
        validate_production_config(Settings(secret_key=secret))
    assert "APP_SECRET_KEY" in str(exc_info.value)


def test_long_random_secret_key_is_accepted() -> None:
    validate_production_config(Settings(secret_key="a" * 64))


@pytest.mark.parametrize("password", [DEFAULT_ADMIN_PASSWORD, "", "short"])
def test_initial_admin_refuses_weak_password(
    monkeypatch, db: Session, password: str
) -> None:
    monkeypatch.setattr(initial_data.settings, "admin_password", password)
    with pytest.raises(InsecureConfigurationError) as exc_info:
        initial_data.create_initial_admin()
    assert "APP_ADMIN_PASSWORD" in str(exc_info.value)


# --- Finding 4: targeted session revocation -----------------------------------
def test_logout_revokes_existing_tokens(client: TestClient, editor: User) -> None:
    headers = login_headers(client, editor.email)
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 200

    logout = client.post("/api/v1/auth/logout", headers=headers)
    assert logout.status_code == 204
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401
    # The revoked token cannot be used to log out again either.
    assert client.post("/api/v1/auth/logout", headers=headers).status_code == 401

    # A fresh login works and is not affected by the old revocation.
    fresh = login_headers(client, editor.email)
    assert client.get("/api/v1/auth/me", headers=fresh).status_code == 200


def test_password_change_revokes_existing_tokens(
    client: TestClient, admin_headers: dict[str, str], editor: User
) -> None:
    old_headers = login_headers(client, editor.email)
    response = client.patch(
        f"/api/v1/users/{editor.id}",
        headers=admin_headers,
        json={"password": "NewPassword123!"},
    )
    assert response.status_code == 200
    assert client.get("/api/v1/auth/me", headers=old_headers).status_code == 401
    assert (
        client.post(
            "/api/v1/auth/login",
            data={"username": editor.email, "password": "Password123!"},
        ).status_code
        == 401
    )
    assert client.get(
        "/api/v1/auth/me", headers=login_headers(client, editor.email, "NewPassword123!")
    ).status_code == 200


def test_logout_only_revokes_the_current_user(
    client: TestClient, admin: User, editor: User
) -> None:
    admin_headers = login_headers(client, admin.email)
    editor_headers = login_headers(client, editor.email)
    assert client.post("/api/v1/auth/logout", headers=editor_headers).status_code == 204
    assert client.get("/api/v1/auth/me", headers=admin_headers).status_code == 200
    assert client.get("/api/v1/auth/me", headers=editor_headers).status_code == 401


def test_invalid_token_version_claim_is_rejected(
    client: TestClient, editor: User
) -> None:
    settings = get_settings()
    for version in ("0", True, -1, [0]):
        token = jwt.encode(
            {
                "sub": str(editor.id),
                "role": "editor",
                "ver": version,
                "iat": datetime.now(timezone.utc),
                "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
            },
            settings.secret_key,
            algorithm=settings.algorithm,
        )
        response = client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}
        )
        assert response.status_code == 401, version

    # Tokens without a "ver" claim (pre-upgrade) count as version 0.
    token = create_access_token(editor.id, Role.EDITOR)
    assert client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}
    ).status_code == 200
