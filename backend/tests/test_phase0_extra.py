"""Additional coverage for Phase 0 infrastructure: DB session helper, initial
data wait loop, model representations and static media serving."""
from collections.abc import Iterator

import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app import initial_data
from app.core import db as app_db
from app.models import (
    Collection,
    CollectionEntry,
    Component,
    Layout,
    Media,
    Page,
    PageElement,
    User,
)


def test_get_db_yields_and_closes_session(monkeypatch: pytest.MonkeyPatch) -> None:
    closed: list[bool] = []

    class FakeSession:
        def close(self) -> None:
            closed.append(True)

    monkeypatch.setattr(app_db, "SessionLocal", lambda: FakeSession())
    generator = app_db.get_db()
    session = next(generator)
    assert isinstance(session, FakeSession)
    assert closed == []
    with pytest.raises(StopIteration):
        next(generator)
    assert closed == [True]


def test_get_db_closes_session_on_error(monkeypatch: pytest.MonkeyPatch) -> None:
    closed: list[bool] = []

    class FakeSession:
        def close(self) -> None:
            closed.append(True)

    monkeypatch.setattr(app_db, "SessionLocal", lambda: FakeSession())
    generator = app_db.get_db()
    next(generator)
    generator.close()
    assert closed == [True]


class _FlakyConnection:
    def __init__(self, failures: int) -> None:
        self.failures = failures
        self.attempts = 0

    def __enter__(self) -> "_FlakyConnection":
        self.attempts += 1
        if self.attempts <= self.failures:
            raise OperationalError("SELECT 1", {}, Exception("down"))
        return self

    def __exit__(self, *args: object) -> None:
        return None


def test_wait_for_database_retries_until_available(monkeypatch: pytest.MonkeyPatch) -> None:
    connection = _FlakyConnection(failures=2)
    monkeypatch.setattr(initial_data.engine, "connect", lambda: connection)
    sleeps: list[float] = []
    monkeypatch.setattr(initial_data.time, "sleep", lambda seconds: sleeps.append(seconds))

    initial_data.wait_for_database(attempts=5, pause_seconds=0.01)
    assert connection.attempts == 3
    assert sleeps == [0.01, 0.01]


def test_wait_for_database_raises_after_max_attempts(monkeypatch: pytest.MonkeyPatch) -> None:
    connection = _FlakyConnection(failures=10)
    monkeypatch.setattr(initial_data.engine, "connect", lambda: connection)
    monkeypatch.setattr(initial_data.time, "sleep", lambda seconds: None)

    with pytest.raises(RuntimeError, match="nach 3 Versuchen"):
        initial_data.wait_for_database(attempts=3, pause_seconds=0)


def test_model_representations_and_urls(db: Session) -> None:
    from app.enums import ContentStatus, ElementKind, Role

    user = User(email="repr@minomi.example", name="Repr", role=Role.ADMIN, password_hash="x")
    layout = Layout(key="repr-layout", name="Repr", slots=[])
    component = Component(key="repr-component", name="Repr", fields=[])
    collection = Collection(key="repr-collection", name="Repr", fields=[])
    db.add_all([user, layout, component, collection])
    db.flush()

    entry = CollectionEntry(collection_id=collection.id, data={})
    page = Page(title="Repr", slug="repr", layout_id=layout.id)
    db.add_all([entry, page])
    db.flush()
    element = PageElement(
        page_id=page.id, slot_key="main", position=0, kind=ElementKind.TEXT, data={}
    )
    media = Media(filename="abc.jpg", content_type="image/jpeg", size_bytes=10)
    db.add_all([element, media])
    db.commit()

    assert "repr@minomi.example" in repr(user)
    assert "repr-layout" in repr(layout)
    assert "repr-component" in repr(component)
    assert "repr-collection" in repr(collection)
    assert f"collection_id={collection.id}" in repr(entry)
    assert "slug='repr'" in repr(page)
    assert "kind=text" in repr(element)
    assert "abc.jpg" in repr(media)
    assert media.url == "/media/abc.jpg"


def test_media_static_files_are_served(client) -> None:
    """Files in the media directory (mounted at import time) are publicly reachable."""
    from pathlib import Path

    from app.core.config import get_settings

    # The StaticFiles mount points at the media dir configured when app.main was
    # imported; the isolated test dir is configured in conftest before that.
    media_dir = Path(get_settings().media_dir)
    media_dir.mkdir(parents=True, exist_ok=True)
    target = media_dir / "static-test-file.txt"
    target.write_text("hello media")
    try:
        response = client.get("/media/static-test-file.txt")
        assert response.status_code == 200
        assert response.text == "hello media"
    finally:
        target.unlink(missing_ok=True)
