"""User management tests (admin only) and role checks."""
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import User
from tests.conftest import login_headers, make_user


def test_users_require_admin(client: TestClient, editor_headers: dict[str, str]) -> None:
    response = client.get("/api/v1/users", headers=editor_headers)
    assert response.status_code == 403


def test_users_require_authentication(client: TestClient) -> None:
    assert client.get("/api/v1/users").status_code == 401
    assert client.post("/api/v1/users", json={}).status_code == 401


def test_list_users(client: TestClient, admin_headers: dict[str, str], admin: User, editor: User) -> None:
    response = client.get("/api/v1/users", headers=admin_headers)
    assert response.status_code == 200
    emails = {user["email"] for user in response.json()}
    assert emails == {admin.email, editor.email}


def test_list_users_pagination(client: TestClient, admin_headers: dict[str, str], admin: User, editor: User) -> None:
    response = client.get("/api/v1/users?limit=1&offset=1", headers=admin_headers)
    assert response.status_code == 200
    assert len(response.json()) == 1


def test_create_user(client: TestClient, admin_headers: dict[str, str]) -> None:
    response = client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={
            "email": "New.User@Minomi.Example",
            "name": "Neue Nutzerin",
            "role": "editor",
            "password": "Password123!",
        },
    )
    assert response.status_code == 201
    body = response.json()
    assert body["email"] == "new.user@minomi.example"
    assert body["role"] == "editor"
    assert body["is_active"] is True
    assert "password" not in body and "password_hash" not in body

    headers = login_headers(client, "new.user@minomi.example")
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 200


def test_create_user_duplicate_email(client: TestClient, admin_headers: dict[str, str], editor: User) -> None:
    response = client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={
            "email": editor.email.upper(),
            "name": "Doppelt",
            "role": "editor",
            "password": "Password123!",
        },
    )
    assert response.status_code == 409
    assert "E-Mail-Adresse" in response.json()["detail"]


def test_create_user_validation_errors(client: TestClient, admin_headers: dict[str, str]) -> None:
    response = client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={"email": "not-an-email", "name": "", "role": "boss", "password": "short"},
    )
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert isinstance(detail, str)
    for field in ("email", "name", "role", "password"):
        assert field in detail


def test_read_user_and_404(client: TestClient, admin_headers: dict[str, str], editor: User) -> None:
    response = client.get(f"/api/v1/users/{editor.id}", headers=admin_headers)
    assert response.status_code == 200
    assert response.json()["id"] == editor.id

    missing = client.get("/api/v1/users/9999", headers=admin_headers)
    assert missing.status_code == 404
    assert "9999" in missing.json()["detail"]


def test_update_user_fields_and_password(
    client: TestClient, db: Session, admin_headers: dict[str, str], editor: User
) -> None:
    response = client.patch(
        f"/api/v1/users/{editor.id}",
        headers=admin_headers,
        json={"name": "Umbenannt", "role": "admin", "is_active": False},
    )
    assert response.status_code == 200
    assert response.json()["name"] == "Umbenannt"
    assert response.json()["role"] == "admin"
    assert response.json()["is_active"] is False

    # Reactivate before testing the login with the new password.
    response = client.patch(
        f"/api/v1/users/{editor.id}",
        headers=admin_headers,
        json={"is_active": True},
    )
    assert response.status_code == 200

    response = client.patch(
        f"/api/v1/users/{editor.id}",
        headers=admin_headers,
        json={"password": "NewPassword123!", "email": "renamed@minomi.example"},
    )
    assert response.status_code == 200
    db.refresh(editor)
    assert editor.email == "renamed@minomi.example"
    headers = login_headers(client, "renamed@minomi.example", "NewPassword123!")
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 200


def test_update_user_email_conflict(
    client: TestClient, admin_headers: dict[str, str], admin: User, editor: User
) -> None:
    response = client.patch(
        f"/api/v1/users/{editor.id}",
        headers=admin_headers,
        json={"email": admin.email},
    )
    assert response.status_code == 409


def test_admin_cannot_demote_or_deactivate_or_delete_self(
    client: TestClient, admin_headers: dict[str, str], admin: User
) -> None:
    demote = client.patch(
        f"/api/v1/users/{admin.id}", headers=admin_headers, json={"role": "editor"}
    )
    assert demote.status_code == 409
    deactivate = client.patch(
        f"/api/v1/users/{admin.id}", headers=admin_headers, json={"is_active": False}
    )
    assert deactivate.status_code == 409
    delete = client.delete(f"/api/v1/users/{admin.id}", headers=admin_headers)
    assert delete.status_code == 409


def test_update_and_delete_other_user(
    client: TestClient, admin_headers: dict[str, str], editor: User
) -> None:
    updated = client.patch(
        f"/api/v1/users/{editor.id}", headers=admin_headers, json={"name": "X"}
    )
    assert updated.status_code == 200

    deleted = client.delete(f"/api/v1/users/{editor.id}", headers=admin_headers)
    assert deleted.status_code == 204

    missing = client.delete(f"/api/v1/users/{editor.id}", headers=admin_headers)
    assert missing.status_code == 404


def test_create_user_with_inactive_flag(client: TestClient, admin_headers: dict[str, str]) -> None:
    response = client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={
            "email": "inactive.new@minomi.example",
            "name": "Inaktiv",
            "role": "editor",
            "password": "Password123!",
            "is_active": False,
        },
    )
    assert response.status_code == 201
    assert response.json()["is_active"] is False

    login = client.post(
        "/api/v1/auth/login",
        data={"username": "inactive.new@minomi.example", "password": "Password123!"},
    )
    assert login.status_code == 403
