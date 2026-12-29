"""Schema validation tests for user schemas (no database needed)."""
import pytest
from pydantic import ValidationError

from app.enums import Role
from app.schemas.user import UserCreate, UserOut, UserUpdate


def test_user_create_defaults_role_to_editor() -> None:
    payload = UserCreate(email="a@b.de", name="A", password="Password123!")
    assert payload.role == Role.EDITOR


def test_user_create_rejects_short_password() -> None:
    with pytest.raises(ValidationError):
        UserCreate(email="a@b.de", name="A", password="short")


def test_user_update_allows_partial() -> None:
    update = UserUpdate(name="Nur Name")
    assert update.name == "Nur Name"
    assert update.email is None


def test_user_out_has_no_password_fields() -> None:
    user = UserOut(
        id=1,
        email="a@b.de",
        name="A",
        role="editor",
        is_active=True,
        created_at="2026-01-01T00:00:00Z",
        updated_at="2026-01-01T00:00:00Z",
    )
    assert "password_hash" not in UserOut.model_fields
    assert "password" not in UserOut.model_fields
    assert user.model_dump()["email"] == "a@b.de"
