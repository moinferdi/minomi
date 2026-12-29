"""Initial data tests: admin creation and default layout."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import initial_data
from app.core.config import get_settings
from app.enums import Role
from app.models import Layout, User


def test_create_initial_admin_and_default_layout(db: Session) -> None:
    initial_data.create_initial_admin()
    initial_data.create_default_layout()

    admin = db.scalar(select(User).where(User.email == get_settings().admin_email))
    assert admin is not None
    assert admin.role == Role.ADMIN

    layout = db.scalar(select(Layout).where(Layout.key == "standard"))
    assert layout is not None
    assert layout.slots == [initial_data.DEFAULT_LAYOUT_SLOT]
    assert layout.slots[0]["key"] == "main"
    assert set(layout.slots[0]["allowed_kinds"]) == {
        "text",
        "image",
        "component",
        "collection",
        "collection_item",
    }


def test_initial_data_is_idempotent(db: Session) -> None:
    initial_data.create_initial_admin()
    initial_data.create_initial_admin()
    initial_data.create_default_layout()
    initial_data.create_default_layout()

    assert len(db.scalars(select(User)).all()) == 1
    assert len(db.scalars(select(Layout)).all()) == 1


def test_main_runs_initialization(monkeypatch, db: Session) -> None:
    monkeypatch.setattr(initial_data, "wait_for_database", lambda: None)
    initial_data.main()
    assert db.scalar(select(User).where(User.role == Role.ADMIN)) is not None
    assert db.scalar(select(Layout).where(Layout.key == "standard")) is not None
