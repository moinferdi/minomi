"""Auth endpoint tests: login, me, inactive users, invalid tokens, rate limit."""
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import create_access_token, decode_token
from app.enums import Role
from app.models import User
from tests.conftest import login_headers, make_user


def test_login_success_returns_bearer_token(client: TestClient, editor: User) -> None:
    response = client.post(
        "/api/v1/auth/login",
        data={"username": " Editor@Minomi.Example ", "password": "Password123!"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    payload = decode_token(body["access_token"])
    assert payload["sub"] == str(editor.id)
    assert payload["role"] == Role.EDITOR.value


def test_login_wrong_password(client: TestClient, editor: User) -> None:
    response = client.post(
        "/api/v1/auth/login",
        data={"username": editor.email, "password": "wrong-password"},
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "E-Mail oder Passwort ist falsch."


def test_login_unknown_email(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/login",
        data={"username": "nobody@minomi.example", "password": "Password123!"},
    )
    assert response.status_code == 401


def test_login_inactive_user(client: TestClient, db: Session) -> None:
    make_user(db, "inactive@minomi.example", is_active=False)
    response = client.post(
        "/api/v1/auth/login",
        data={"username": "inactive@minomi.example", "password": "Password123!"},
    )
    assert response.status_code == 403
    assert "deaktiviert" in response.json()["detail"]


def test_login_rate_limited(client: TestClient, editor: User) -> None:
    for _ in range(5):
        response = client.post(
            "/api/v1/auth/login",
            data={"username": editor.email, "password": "wrong"},
        )
        assert response.status_code == 401
    response = client.post(
        "/api/v1/auth/login",
        data={"username": editor.email, "password": "wrong"},
    )
    assert response.status_code == 429
    assert "Zu viele Anfragen" in response.json()["detail"]


def test_me_requires_token(client: TestClient) -> None:
    response = client.get("/api/v1/auth/me")
    assert response.status_code == 401


def test_me_returns_current_user(
    client: TestClient, admin_headers: dict[str, str], admin: User
) -> None:
    response = client.get("/api/v1/auth/me", headers=admin_headers)
    assert response.status_code == 200
    body = response.json()
    assert body["email"] == admin.email
    assert body["role"] == "admin"
    assert "password_hash" not in body


def test_me_invalid_token(client: TestClient) -> None:
    response = client.get(
        "/api/v1/auth/me", headers={"Authorization": "Bearer not-a-token"}
    )
    assert response.status_code == 401


def test_me_deactivated_user_token_rejected(
    client: TestClient, db: Session, editor: User
) -> None:
    token = create_access_token(editor.id, Role.EDITOR)
    editor.is_active = False
    db.add(editor)
    db.commit()
    response = client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 401


def test_me_token_for_deleted_user_rejected(client: TestClient, db: Session) -> None:
    user = make_user(db, "temp@minomi.example")
    token = create_access_token(user.id, Role.EDITOR)
    db.delete(user)
    db.commit()
    response = client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 401
