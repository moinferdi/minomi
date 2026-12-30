"""Regression tests for the Phase 1 review findings (backend)."""
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.enums import ContentStatus, ElementKind, Role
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


def _field(key: str, ftype: str, **extra) -> dict:
    data = {"key": key, "label": key.title(), "type": ftype}
    data.update(extra)
    return data


def _create_collection(client, headers, key="items", fields=None, **extra):
    payload = {
        "key": key,
        "name": extra.pop("name", "Items"),
        "fields": fields if fields is not None else [_field("title", "text")],
    }
    payload.update(extra)
    response = client.post("/api/v1/collections", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


# --- Finding 1: reserved field keys -----------------------------------------
def test_reserved_field_keys_are_rejected(client: TestClient, admin_headers) -> None:
    for key in ("model_config", "model_dump", "model_validate"):
        response = client.post(
            "/api/v1/collections",
            headers=admin_headers,
            json={"key": "reserved", "name": "Reserved", "fields": [_field(key, "text")]},
        )
        assert response.status_code == 422
        assert "reserviert" in response.json()["detail"]


# --- Finding 2: sort must not resolve arbitrary model attributes -------------
def test_sort_cannot_use_model_attributes(
    client: TestClient, admin_headers, editor_headers
) -> None:
    collection = _create_collection(client, admin_headers)
    cid = collection["id"]
    for title in ("B", "A", "C"):
        assert client.post(
            f"/api/v1/collections/{cid}/entries",
            headers=editor_headers,
            json={"data": {"title": title}},
        ).status_code == 201

    for bad in ("collection:asc", "metadata:asc", "registry:desc", "data:asc"):
        response = client.get(
            f"/api/v1/collections/{cid}/entries?sort={bad}", headers=editor_headers
        )
        assert response.status_code == 422

    sorted_response = client.get(
        f"/api/v1/collections/{cid}/entries?sort=title:desc", headers=editor_headers
    )
    assert [entry["data"]["title"] for entry in sorted_response.json()] == ["C", "B", "A"]

    # A field that collides with a column name sorts by the field value.
    col = _create_collection(
        client, admin_headers, key="collide", fields=[_field("status", "text")]
    )
    for value in ("z", "a"):
        client.post(
            f"/api/v1/collections/{col['id']}/entries",
            headers=editor_headers,
            json={"data": {"status": value}},
        )
    response = client.get(
        f"/api/v1/collections/{col['id']}/entries?sort=status:asc", headers=editor_headers
    )
    assert [entry["data"]["status"] for entry in response.json()] == ["a", "z"]


# --- Finding 3: explicit null in PATCH is rejected ---------------------------
def test_patch_rejects_explicit_null_for_non_nullable_fields(
    client: TestClient, admin_headers, editor: User
) -> None:
    for field in ("email", "name", "role", "is_active", "password"):
        response = client.patch(
            f"/api/v1/users/{editor.id}", headers=admin_headers, json={field: None}
        )
        assert response.status_code == 422, field
        assert "darf nicht null sein" in response.json()["detail"]

    collection = _create_collection(client, admin_headers)
    for field in ("key", "name", "fields"):
        response = client.patch(
            f"/api/v1/collections/{collection['id']}",
            headers=admin_headers,
            json={field: None},
        )
        assert response.status_code == 422, field
    # Nullable fields may still be cleared.
    cleared = client.patch(
        f"/api/v1/collections/{collection['id']}",
        headers=admin_headers,
        json={"description": None, "title_field": None},
    )
    assert cleared.status_code == 200
    assert cleared.json()["description"] is None


# --- Finding 4: long explicit slugs are bounded ------------------------------
def test_long_explicit_slug_is_bounded(
    client: TestClient, admin_headers, editor_headers
) -> None:
    collection = _create_collection(client, admin_headers)
    response = client.post(
        f"/api/v1/collections/{collection['id']}/entries",
        headers=editor_headers,
        json={"data": {"title": "X"}, "slug": "ä" * 200},
    )
    assert response.status_code == 201, response.text
    assert len(response.json()["slug"]) <= 240


# --- Finding 5: component instances are scanned for media/entry references ----
def _component_setup(db: Session) -> tuple[Media, Page, Component, CollectionEntry, Collection]:
    layout = Layout(key="l", name="L", slots=[{"key": "main", "label": "Main"}])
    media = Media(filename="c.jpg", content_type="image/jpeg", size_bytes=1)
    collection = Collection(key="things", name="Things", fields=[_field("title", "text")])
    db.add_all([layout, media, collection])
    db.flush()
    entry = CollectionEntry(collection_id=collection.id, data={"title": "E"})
    component = Component(
        key="hero",
        name="Hero",
        fields=[
            _field("image", "media"),
            _field("ref", "relation", options={"collection_id": collection.id}),
        ],
    )
    db.add_all([entry, component])
    db.flush()
    page = Page(title="Start", slug="start", layout_id=layout.id)
    db.add(page)
    db.flush()
    element = PageElement(
        page_id=page.id,
        slot_key="main",
        position=0,
        kind=ElementKind.COMPONENT,
        data={"component_id": component.id, "data": {"image": media.id, "ref": entry.id}},
    )
    db.add(element)
    db.commit()
    return media, page, component, entry, collection


def test_media_used_in_component_instance_cannot_be_deleted(
    client: TestClient, db: Session, admin_headers
) -> None:
    media, page, component, _, _ = _component_setup(db)
    response = client.delete(f"/api/v1/media/{media.id}", headers=admin_headers)
    assert response.status_code == 409
    assert "Block" in response.json()["detail"]
    assert page.title in response.json()["detail"]


def test_entry_used_in_component_instance_cannot_be_deleted(
    client: TestClient, db: Session, editor_headers
) -> None:
    _, page, component, entry, collection = _component_setup(db)
    response = client.delete(
        f"/api/v1/collections/{collection.id}/entries/{entry.id}",
        headers=editor_headers,
    )
    assert response.status_code == 409
    assert "Block" in response.json()["detail"]
    assert page.title in response.json()["detail"]


def test_media_used_as_field_default_cannot_be_deleted(
    client: TestClient, db: Session, admin_headers
) -> None:
    media = Media(filename="d.jpg", content_type="image/jpeg", size_bytes=1)
    db.add(media)
    db.commit()
    collection = _create_collection(
        client,
        admin_headers,
        key="withdefault",
        fields=[_field("image", "media", default=media.id)],
    )
    component = Component(
        key="c", name="C", fields=[_field("image", "media", default=media.id)]
    )
    db.add(component)
    db.commit()
    response = client.delete(f"/api/v1/media/{media.id}", headers=admin_headers)
    assert response.status_code == 409
    assert collection["name"] in response.json()["detail"]
    assert "Block 'C'" in response.json()["detail"]
    assert "Standardwert" in response.json()["detail"]


# --- Finding 6: IntegrityError -> 409 -----------------------------------------
def test_integrity_errors_are_mapped_to_409(
    client: TestClient, db: Session, admin_headers, editor_headers
) -> None:
    from tests import conftest

    collection = _create_collection(client, admin_headers)
    cid = collection["id"]
    original_factory = conftest.TestingSessionLocal

    class CommitFailingSession:
        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, name):
            return getattr(self._inner, name)

        def commit(self):
            raise IntegrityError("stmt", {}, Exception("duplicate"))

        def rollback(self):
            return self._inner.rollback()

        def close(self):
            return self._inner.close()

    with patch.object(conftest, "TestingSessionLocal", side_effect=lambda: CommitFailingSession(original_factory())):
        response = client.post(
            f"/api/v1/collections/{cid}/entries",
            headers=editor_headers,
            json={"data": {"title": "A"}},
        )
    assert response.status_code == 409
    assert "Slug" in response.json()["detail"]

    with patch.object(conftest, "TestingSessionLocal", side_effect=lambda: CommitFailingSession(original_factory())):
        response = client.post(
            "/api/v1/collections",
            headers=admin_headers,
            json={"key": "other", "name": "Other", "fields": []},
        )
    assert response.status_code == 409
    assert "Key" in response.json()["detail"]

    with patch.object(conftest, "TestingSessionLocal", side_effect=lambda: CommitFailingSession(original_factory())):
        response = client.patch(
            f"/api/v1/collections/{cid}",
            headers=admin_headers,
            json={"name": "Neu"},
        )
    assert response.status_code == 409
    assert response.json()["detail"] == (
        "Die Sammlung konnte nicht gespeichert werden. Bitte prüfe Key und Referenzen."
    )

    with patch.object(conftest, "TestingSessionLocal", side_effect=lambda: CommitFailingSession(original_factory())):
        response = client.post(
            "/api/v1/users",
            headers=admin_headers,
            json={
                "email": "new@minomi.example",
                "name": "N",
                "role": "editor",
                "password": "Password123!",
            },
        )
    assert response.status_code == 409
    assert "E-Mail" in response.json()["detail"]

    # Entry update path too
    created = client.post(
        f"/api/v1/collections/{cid}/entries",
        headers=editor_headers,
        json={"data": {"title": "B"}},
    ).json()
    with patch.object(conftest, "TestingSessionLocal", side_effect=lambda: CommitFailingSession(original_factory())):
        response = client.patch(
            f"/api/v1/collections/{cid}/entries/{created['id']}",
            headers=editor_headers,
            json={"data": {"title": "C"}},
        )
    assert response.status_code == 409

    # Collection update path too
    with patch.object(conftest, "TestingSessionLocal", side_effect=lambda: CommitFailingSession(original_factory())):
        response = client.patch(
            f"/api/v1/collections/{cid}", headers=admin_headers, json={"name": "Neu"}
        )
    assert response.status_code == 409

    # User update path too
    from tests.conftest import make_user

    other = make_user(db, "other@minomi.example")
    with patch.object(conftest, "TestingSessionLocal", side_effect=lambda: CommitFailingSession(original_factory())):
        response = client.patch(
            f"/api/v1/users/{other.id}", headers=admin_headers, json={"name": "X"}
        )
    assert response.status_code == 409


# --- Finding 7: huge numbers / non-finite options ----------------------------
def test_number_overflow_and_non_finite_options_are_422(
    client: TestClient, db: Session, admin_headers, editor_headers
) -> None:
    from fastapi import HTTPException

    from app.services.fields import validate_field_definitions

    collection = _create_collection(
        client, admin_headers, key="nums", fields=[_field("amount", "number")]
    )
    cid = collection["id"]
    huge = 10**400
    response = client.post(
        f"/api/v1/collections/{cid}/entries",
        headers=editor_headers,
        json={"data": {"amount": huge}},
    )
    assert response.status_code == 201, response.text

    for value in (float("inf"), float("-inf"), float("nan")):
        try:
            validate_field_definitions(
                [_field("amount", "number", options={"min": value})], db
            )
            raise AssertionError("expected HTTPException")
        except HTTPException as exc:
            assert exc.status_code == 422

    # A huge integer default is valid and must not crash with OverflowError.
    normalized = validate_field_definitions(
        [_field("amount", "number", default=10**400, options={"integer": True})], db
    )
    assert normalized[0]["default"] == 10**400

    # A huge value is accepted for a number field (stored as numeric), never a 500.
    ratio = validate_field_definitions([_field("ratio", "number", default=10**400)], db)
    assert ratio[0]["default"] == 10**400


# --- Finding 8: empty lists count as empty for schema evolution --------------
def test_empty_multiselect_list_does_not_block_schema_removal(
    client: TestClient, admin_headers, editor_headers
) -> None:
    collection = _create_collection(
        client,
        admin_headers,
        key="tags",
        fields=[
            _field("title", "text"),
            _field(
                "tags",
                "multiselect",
                options={"choices": [{"value": "a", "label": "A"}]},
            ),
        ],
    )
    cid = collection["id"]
    created = client.post(
        f"/api/v1/collections/{cid}/entries",
        headers=editor_headers,
        json={"data": {"title": "T", "tags": []}},
    )
    assert created.status_code == 201
    assert created.json()["data"]["tags"] is None

    updated = client.patch(
        f"/api/v1/collections/{cid}",
        headers=admin_headers,
        json={"fields": [_field("title", "text")]},
    )
    assert updated.status_code == 200


# --- Finding 9: DB stores lowercase enum values ------------------------------
def test_database_stores_lowercase_enum_values(client: TestClient, db: Session, admin_headers, editor) -> None:
    from sqlalchemy import text

    collection = _create_collection(client, admin_headers)
    client.post(
        f"/api/v1/collections/{collection['id']}/entries",
        headers=admin_headers,
        json={"data": {"title": "T"}},
    )
    role = db.execute(text("SELECT role FROM users WHERE id = :id"), {"id": editor.id}).scalar()
    status = db.execute(text("SELECT status FROM collection_entries")).scalar()
    assert role == "editor"
    assert status == "draft"


# --- Finding 11: relative/protocol-relative links are stripped ----------------
def test_richtext_strips_relative_and_protocol_relative_links(
    client: TestClient, admin_headers, editor_headers
) -> None:
    collection = _create_collection(
        client,
        admin_headers,
        key="rt",
        fields=[_field("body", "richtext")],
    )
    response = client.post(
        f"/api/v1/collections/{collection['id']}/entries",
        headers=editor_headers,
        json={
            "data": {
                "body": '<p><a href="/intern">i</a><a href="//evil.example">e</a>'
                '<a href="https://ok.example">o</a></p>'
            }
        },
    )
    body = response.json()["data"]["body"]
    assert 'href="/intern"' not in body
    assert "evil.example" not in body
    assert 'href="https://ok.example"' in body


# --- Finding 12: LIKE wildcards are escaped ----------------------------------
def test_search_treats_wildcards_literally(
    client: TestClient, admin_headers, editor_headers
) -> None:
    collection = _create_collection(client, admin_headers, title_field="title")
    cid = collection["id"]
    for title in ("100% echt", "100 Prozent", "unter_strich", "unterstrich"):
        client.post(
            f"/api/v1/collections/{cid}/entries",
            headers=editor_headers,
            json={"data": {"title": title}},
        )
    response = client.get(
        f"/api/v1/collections/{cid}/entries?q=%25", headers=editor_headers
    )
    assert [entry["data"]["title"] for entry in response.json()] == ["100% echt"]
    response = client.get(
        f"/api/v1/collections/{cid}/entries?q=_", headers=editor_headers
    )
    assert [entry["data"]["title"] for entry in response.json()] == ["unter_strich"]

    # Media search escaping (upload two files with different names).
    from tests.images import PNG

    png = PNG
    client.post(
        "/api/v1/media",
        headers=editor_headers,
        files={"file": ("a%b.png", png, "image/png")},
    )
    client.post(
        "/api/v1/media",
        headers=editor_headers,
        files={"file": ("axb.png", png, "image/png")},
    )
    response = client.get("/api/v1/media?q=%25", headers=editor_headers)
    assert len(response.json()) == 1
    assert response.json()[0]["original_filename"] == "a%b.png"


# --- Finding 20: PATCH sanitizes original_filename ---------------------------
def test_patch_media_sanitizes_original_filename(
    client: TestClient, editor_headers
) -> None:
    from tests.images import PNG

    png = PNG
    created = client.post(
        "/api/v1/media",
        headers=editor_headers,
        files={"file": ("a.png", png, "image/png")},
    ).json()
    response = client.patch(
        f"/api/v1/media/{created['id']}",
        headers=editor_headers,
        json={"original_filename": "../secret.png"},
    )
    assert response.status_code == 200
    assert response.json()["original_filename"] == "secret.png"

    cleaned = client.patch(
        f"/api/v1/media/{created['id']}",
        headers=editor_headers,
        json={"original_filename": "C:\\pfad\\bild\x07.png"},
    )
    assert cleaned.status_code == 200
    assert cleaned.json()["original_filename"] == "bild.png"


# --- Finding 22: malformed token subject -> 401 ------------------------------
def test_token_with_non_scalar_subject_is_rejected(client: TestClient) -> None:
    from datetime import datetime, timedelta, timezone

    import jwt

    from app.core.config import get_settings

    settings = get_settings()
    now = datetime.now(timezone.utc)
    for subject in (None, ["1"], {"id": 1}, True):
        token = jwt.encode(
            {"sub": subject, "role": "admin", "iat": now, "exp": now + timedelta(minutes=5)},
            settings.secret_key,
            algorithm=settings.algorithm,
        )
        response = client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}
        )
        assert response.status_code == 401, subject


# --- Validation error format is a German string ------------------------------
def test_request_validation_errors_are_german_strings(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/login",
        data={"username": "x"},
    )
    assert response.status_code == 422
    assert isinstance(response.json()["detail"], str)
    assert "password" in response.json()["detail"]

    login = client.post(
        "/api/v1/auth/login",
        data={"username": "admin@minomi.example", "password": "wrong"},
    )
    assert login.status_code == 401


# --- Media upload cleans up the stored file when the DB commit fails ----------
def test_media_upload_removes_file_when_commit_fails(
    client: TestClient, editor_headers
) -> None:
    from pathlib import Path
    from unittest.mock import patch

    from sqlalchemy.exc import IntegrityError

    from app.core.config import get_settings
    from tests import conftest

    from tests.images import PNG

    png = PNG
    original_factory = conftest.TestingSessionLocal

    class CommitFailingSession:
        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, name):
            return getattr(self._inner, name)

        def commit(self):
            raise IntegrityError("stmt", {}, Exception("duplicate"))

        def rollback(self):
            return self._inner.rollback()

        def close(self):
            return self._inner.close()

    media_dir = Path(get_settings().media_dir)
    before = set(media_dir.glob("*"))
    with patch.object(conftest, "TestingSessionLocal", side_effect=lambda: CommitFailingSession(original_factory())):
        response = client.post(
            "/api/v1/media",
            headers=editor_headers,
            files={"file": ("x.png", png, "image/png")},
        )
    assert response.status_code == 409
    assert set(media_dir.glob("*")) == before


# --- Component relation (multiple) blocks entry deletion ----------------------
def test_entry_used_in_component_multiple_relation_cannot_be_deleted(
    client: TestClient, db: Session, editor_headers
) -> None:
    layout = Layout(key="l2", name="L2", slots=[])
    collection = Collection(key="c2", name="C2", fields=[_field("title", "text")])
    db.add_all([layout, collection])
    db.flush()
    entry = CollectionEntry(collection_id=collection.id, data={"title": "E"})
    component = Component(
        key="list",
        name="Liste",
        fields=[
            _field(
                "refs",
                "relation",
                options={"collection_id": collection.id, "multiple": True},
            )
        ],
    )
    db.add_all([entry, component])
    db.flush()
    page = Page(title="P", slug="p2", layout_id=layout.id)
    db.add(page)
    db.flush()
    db.add(
        PageElement(
            page_id=page.id,
            slot_key="main",
            position=0,
            kind=ElementKind.COMPONENT,
            data={"component_id": component.id, "data": {"refs": [entry.id]}},
        )
    )
    db.commit()
    response = client.delete(
        f"/api/v1/collections/{collection.id}/entries/{entry.id}",
        headers=editor_headers,
    )
    assert response.status_code == 409
    assert "Block 'Liste'" in response.json()["detail"]


# --- Optional empty lists count as empty for schema evolution -----------------
def test_optional_relation_list_counts_as_empty(
    client: TestClient, admin_headers, editor_headers
) -> None:
    target = _create_collection(client, admin_headers, key="targets")
    source = _create_collection(
        client,
        admin_headers,
        key="sources",
        fields=[
            _field("title", "text"),
            _field(
                "links",
                "relation",
                options={"collection_id": target["id"], "multiple": True},
            ),
        ],
    )
    created = client.post(
        f"/api/v1/collections/{source['id']}/entries",
        headers=editor_headers,
        json={"data": {"title": "S", "links": []}},
    )
    assert created.status_code == 201
    assert created.json()["data"]["links"] is None

    updated = client.patch(
        f"/api/v1/collections/{source['id']}",
        headers=admin_headers,
        json={"fields": [_field("title", "text")]},
    )
    assert updated.status_code == 200


# --- German validation messages for schema payloads ----------------------------
def test_schema_validation_errors_are_german(client: TestClient, admin_headers) -> None:
    unknown_option = client.post(
        "/api/v1/collections",
        headers=admin_headers,
        json={
            "key": "lang",
            "name": "Lang",
            "fields": [_field("t", "text", options={"nope": 1})],
        },
    )
    assert unknown_option.status_code == 422
    assert "Unbekannte Option" in unknown_option.json()["detail"]

    bad_enum = client.post(
        "/api/v1/collections",
        headers=admin_headers,
        json={"key": "Bad Key", "name": "", "fields": [{"key": "x", "label": "", "type": "nope"}]},
    )
    assert bad_enum.status_code == 422
    detail = bad_enum.json()["detail"]
    assert isinstance(detail, str)
    assert "key" in detail and "name" in detail and "type" in detail

    extra = client.post(
        "/api/v1/collections",
        headers=admin_headers,
        json={
            "key": "extra",
            "name": "Extra",
            "fields": [{**_field("t", "text"), "bogus": 1}],
        },
    )
    assert extra.status_code == 422
    assert isinstance(extra.json()["detail"], str)
    assert "bogus" in extra.json()["detail"]


# --- Remaining branch coverage: German validation message variants ------------
def test_german_validation_message_variants(client: TestClient, admin_headers) -> None:
    long_key = "a" * 101
    response = client.post(
        "/api/v1/collections",
        headers=admin_headers,
        json={
            "key": "msg",
            "name": "Msg",
            "fields": [
                {"key": long_key, "label": "L", "type": "text"},
                {"key": "n", "label": "N", "type": "number"},
            ],
        },
    )
    assert response.status_code == 422
    assert "höchstens 100 Zeichen" in response.json()["detail"]

    short = client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={"email": "a@b.de", "name": "N", "role": "editor", "password": "short"},
    )
    assert short.status_code == 422
    assert "mindestens 8 Zeichen" in short.json()["detail"]

    pattern = client.post(
        "/api/v1/collections",
        headers=admin_headers,
        json={"key": "Upper", "name": "N", "fields": []},
    )
    assert pattern.status_code == 422
    assert "ungültiges Format" in pattern.json()["detail"]

    wrong_types = client.post(
        "/api/v1/collections",
        headers=admin_headers,
        json={"key": "types", "name": "N", "fields": "not-a-list"},
    )
    assert wrong_types.status_code == 422
    assert isinstance(wrong_types.json()["detail"], str)

    bool_error = client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={
            "email": "b@b.de",
            "name": "N",
            "role": "editor",
            "password": "Password123!",
            "is_active": "maybe",
        },
    )
    assert bool_error.status_code == 422
    assert "Wahrheitswert" in bool_error.json()["detail"]

    int_error = client.get("/api/v1/users?limit=abc", headers=admin_headers)
    assert int_error.status_code == 422
    assert "Ganzzahl" in int_error.json()["detail"]

    # Unknown enum value (role) and a non-object JSON body are German too.
    enum_error = client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={"email": "e@b.de", "name": "N", "role": "boss", "password": "Password123!"},
    )
    assert enum_error.status_code == 422
    assert "erlaubten Werte" in enum_error.json()["detail"]

    body_error = client.post(
        "/api/v1/collections",
        headers=admin_headers,
        json=["not", "an", "object"],
    )
    assert body_error.status_code == 422
    assert isinstance(body_error.json()["detail"], str)

    string_error = client.post(
        "/api/v1/collections",
        headers=admin_headers,
        json={"key": 123, "name": "N", "fields": []},
    )
    assert string_error.status_code == 422
    assert "Text" in string_error.json()["detail"]

    # Fallback branch for unknown validation error types.
    from app.services.fields import _german_pydantic_message

    assert _german_pydantic_message({"type": "something_else", "msg": "weird"}) == "ist ungültig."

    list_error = client.post(
        "/api/v1/collections",
        headers=admin_headers,
        json={"key": "list", "name": "N", "fields": {"a": 1}},
    )
    assert list_error.status_code == 422
    assert isinstance(list_error.json()["detail"], str)


# --- Component relation pointing to a different collection is ignored ---------
def test_component_relation_to_other_collection_does_not_block_entry(
    client: TestClient, db: Session, editor_headers
) -> None:
    layout = Layout(key="l3", name="L3", slots=[])
    other = Collection(key="other", name="Other", fields=[_field("title", "text")])
    collection = Collection(key="mine", name="Mine", fields=[_field("title", "text")])
    db.add_all([layout, other, collection])
    db.flush()
    entry = CollectionEntry(collection_id=collection.id, data={"title": "E"})
    other_entry = CollectionEntry(collection_id=other.id, data={"title": "O"})
    component = Component(
        key="other-block",
        name="OtherBlock",
        fields=[_field("ref", "relation", options={"collection_id": other.id})],
    )
    db.add_all([entry, other_entry, component])
    db.flush()
    page = Page(title="P", slug="p3", layout_id=layout.id)
    db.add(page)
    db.flush()
    db.add(
        PageElement(
            page_id=page.id,
            slot_key="main",
            position=0,
            kind=ElementKind.COMPONENT,
            data={"component_id": component.id, "data": {"ref": other_entry.id}},
        )
    )
    db.commit()
    response = client.delete(
        f"/api/v1/collections/{collection.id}/entries/{entry.id}",
        headers=editor_headers,
    )
    assert response.status_code == 204


# --- Last uncovered lines -------------------------------------------------------


def test_generic_validation_error_without_field(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/login",
        content="not-json",
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 422
    assert isinstance(response.json()["detail"], str)
    assert response.json()["detail"]


def test_main_logs_sample_data_note(monkeypatch) -> None:
    from unittest.mock import patch

    from app import initial_data

    monkeypatch.setattr(initial_data, "wait_for_database", lambda: None)
    monkeypatch.setattr(initial_data, "create_initial_admin", lambda: None)
    monkeypatch.setattr(initial_data, "create_default_layout", lambda: None)
    monkeypatch.setattr(initial_data.settings, "seed_sample_data", True)
    with patch.object(initial_data.logger, "info") as info:
        initial_data.main()
    assert any("Phase 4" in str(call.args[0]) for call in info.call_args_list)


def test_entry_rejects_unknown_json_field_and_bad_status(client: TestClient, admin_headers, editor_headers) -> None:
    collection = _create_collection(client, admin_headers, key="strict")
    cid = collection["id"]
    unknown = client.post(
        f"/api/v1/collections/{cid}/entries",
        headers=editor_headers,
        json={"data": {"title": "T", "bogus": 1}},
    )
    assert unknown.status_code == 422
    assert "bogus" in unknown.json()["detail"]

    bad_status = client.post(
        f"/api/v1/collections/{cid}/entries",
        headers=editor_headers,
        json={"data": {"title": "T"}, "status": "archived"},
    )
    assert bad_status.status_code == 422
    assert "erlaubten Werte" in bad_status.json()["detail"]



def test_initial_data_module_entrypoint(monkeypatch, db: Session) -> None:
    import runpy

    from sqlalchemy import select

    from app import initial_data

    monkeypatch.setattr(initial_data.settings, "seed_sample_data", False)
    monkeypatch.setattr(initial_data.time, "sleep", lambda seconds: None)
    runpy.run_module("app.initial_data", run_name="__main__")
    assert db.scalar(select(User).where(User.role == Role.ADMIN)) is not None
    assert db.scalar(select(Layout).where(Layout.key == "standard")) is not None


# --- Follow-up review fixes ----------------------------------------------------
def test_email_validation_error_is_german(client: TestClient, admin_headers) -> None:
    response = client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={"email": "not-an-email", "name": "N", "role": "editor", "password": "Password123!"},
    )
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert "keine gültige E-Mail-Adresse" in detail
    assert "value is not a valid" not in detail


def test_validation_error_keeps_nested_body_segments(client: TestClient, admin_headers) -> None:
    response = client.post(
        "/api/v1/collections",
        headers=admin_headers,
        json={
            "key": "nested",
            "name": "Nested",
            "fields": [{"key": "body", "label": "B", "type": "text", "bogus": 1}],
        },
    )
    assert response.status_code == 422
    assert "fields.0.bogus" in response.json()["detail"]

    # A nested segment literally named "body" is preserved in the path.
    nested = client.post(
        "/api/v1/collections",
        headers=admin_headers,
        json={
            "key": "nested2",
            "name": "Nested",
            "fields": [{"key": "body", "label": "B", "type": "text", "options": {"x": 1}}],
        },
    )
    assert nested.status_code == 422
    assert "body" in nested.json()["detail"]


def test_limit_validation_errors_are_german(client: TestClient, admin_headers) -> None:
    too_small = client.get("/api/v1/users?limit=0", headers=admin_headers)
    assert too_small.status_code == 422
    assert "mindestens 1" in too_small.json()["detail"]
    too_big = client.get("/api/v1/users?limit=500", headers=admin_headers)
    assert too_big.status_code == 422
    assert "höchstens 100" in too_big.json()["detail"]


def test_invalid_json_body_error_is_german(client: TestClient, admin_headers) -> None:
    response = client.post(
        "/api/v1/collections",
        headers={**admin_headers, "Content-Type": "application/json"},
        content="{not json",
    )
    assert response.status_code == 422
    assert "kein gültiges JSON" in response.json()["detail"]


def test_entry_update_rejects_explicit_null_for_data_and_status(
    client: TestClient, admin_headers, editor_headers
) -> None:
    collection = _create_collection(client, admin_headers)
    created = client.post(
        f"/api/v1/collections/{collection['id']}/entries",
        headers=editor_headers,
        json={"data": {"title": "T"}},
    ).json()
    for field in ("data", "status"):
        response = client.patch(
            f"/api/v1/collections/{collection['id']}/entries/{created['id']}",
            headers=editor_headers,
            json={field: None},
        )
        assert response.status_code == 422
        assert "darf nicht null sein" in response.json()["detail"]


def test_entry_used_as_relation_default_cannot_be_deleted(
    client: TestClient, admin_headers, editor_headers
) -> None:
    target = _create_collection(client, admin_headers, key="target")
    entry = client.post(
        f"/api/v1/collections/{target['id']}/entries",
        headers=editor_headers,
        json={"data": {"title": "T"}},
    ).json()
    _create_collection(
        client,
        admin_headers,
        key="holder",
        fields=[
            _field("title", "text"),
            _field("ref", "relation", default=entry["id"], options={"collection_id": target["id"]}),
        ],
    )
    response = client.delete(
        f"/api/v1/collections/{target['id']}/entries/{entry['id']}",
        headers=editor_headers,
    )
    assert response.status_code == 409
    assert "Standardwert" in response.json()["detail"]


def test_component_relation_default_blocks_entry_deletion(
    client: TestClient, db: Session, editor_headers
) -> None:
    target = _create_collection(client, admin_headers=None, key="x") if False else None
    collection = Collection(key="targets2", name="Targets", fields=[_field("title", "text")])
    db.add(collection)
    db.flush()
    entry = CollectionEntry(collection_id=collection.id, data={"title": "E"})
    component = Component(
        key="def-block",
        name="DefaultBlock",
        fields=[
            _field(
                "ref",
                "relation",
                default=None,
                options={"collection_id": collection.id},
            )
        ],
    )
    db.add_all([entry, component])
    db.commit()
    # Set the default directly (validation would require the entry to exist first).
    component.fields = [
        _field("ref", "relation", default=entry.id, options={"collection_id": collection.id})
    ]
    db.add(component)
    db.commit()
    response = client.delete(
        f"/api/v1/collections/{collection.id}/entries/{entry.id}",
        headers=editor_headers,
    )
    assert response.status_code == 409
    assert "Block 'DefaultBlock'" in response.json()["detail"]
    assert "Standardwert" in response.json()["detail"]


def test_huge_ids_and_offsets_are_rejected_with_422(client: TestClient, admin_headers) -> None:
    too_large = 2_147_483_648
    for path in (
        f"/api/v1/collections/{too_large}",
        f"/api/v1/collections/{too_large}/entries",
        f"/api/v1/media/{too_large}",
        f"/api/v1/users/{too_large}",
    ):
        response = client.get(path, headers=admin_headers)
        assert response.status_code == 422, path
    collection = _create_collection(client, admin_headers, key="huge-ids")
    cid = collection["id"]
    entry = client.post(
        f"/api/v1/collections/{cid}/entries",
        headers=admin_headers,
        json={"data": {"title": "A"}},
    ).json()
    for path in (
        f"/api/v1/collections/{cid}/entries/{too_large}",
        f"/api/v1/collections/{too_large}/entries/{entry['id']}",
    ):
        response = client.get(path, headers=admin_headers)
        assert response.status_code == 422, path
    assert (
        client.patch(
            f"/api/v1/collections/{cid}/entries/{too_large}",
            headers=admin_headers,
            json={"data": {"title": "B"}},
        ).status_code
        == 422
    )
    assert (
        client.delete(
            f"/api/v1/collections/{cid}/entries/{too_large}",
            headers=admin_headers,
        ).status_code
        == 422
    )
    for path in (
        "/api/v1/users",
        "/api/v1/media",
        "/api/v1/collections",
        "/api/v1/components",
        "/api/v1/layouts",
    ):
        response = client.get(f"{path}?offset={too_large}", headers=admin_headers)
        assert response.status_code == 422, path


def test_token_with_huge_subject_is_rejected(client: TestClient) -> None:
    from datetime import datetime, timedelta, timezone

    import jwt

    from app.core.config import get_settings

    settings = get_settings()
    now = datetime.now(timezone.utc)
    token = jwt.encode(
        {
            "sub": "2147483648",
            "role": "admin",
            "iat": now,
            "exp": now + timedelta(minutes=5),
        },
        settings.secret_key,
        algorithm=settings.algorithm,
    )
    response = client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 401


def test_legacy_collection_fields_and_malformed_options_are_tolerated(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    collection = Collection(
        key="legacy-fields",
        name="Legacy",
        fields=[
            {
                "key": "rel",
                "label": "Rel",
                "type": "relation",
                "options": "kaputt",
            },
            {"key": "t", "label": "T", "type": "text", "legacy_flag": True},
            "kaputt",
        ],
    )
    db.add(collection)
    db.commit()
    db.refresh(collection)

    read = client.get(
        f"/api/v1/collections/{collection.id}", headers=admin_headers
    )
    assert read.status_code == 200, read.text
    assert read.json()["fields"][0]["options"] == {}
    assert read.json()["fields"][1]["key"] == "t"
    assert read.json()["fields"][2]["key"] == ""

    listing = client.get("/api/v1/collections", headers=admin_headers)
    assert listing.status_code == 200
    assert listing.json()[0]["fields"] == read.json()["fields"]

    # Reference and schema checks must not crash on non-dict options.
    from app.services.references import collection_references

    assert collection_references(db, collection.id) == []

    target = Collection(
        key="legacy-target",
        name="Target",
        fields=[{"key": "title", "label": "T", "type": "text"}],
    )
    db.add(target)
    db.commit()
    db.refresh(target)
    select_collection = Collection(
        key="legacy-select",
        name="Select",
        fields=[
            {
                "key": "level",
                "label": "Level",
                "type": "select",
                "options": "kaputt",
            }
        ],
    )
    db.add(select_collection)
    db.commit()
    from app.services.schema_rules import check_schema_update

    check_schema_update(
        db,
        select_collection,
        [{"key": "level", "label": "Level", "type": "select", "options": {}}],
        None,
        None,
    )


def test_legacy_slot_schema_direct_validation() -> None:
    from app.enums import ElementKind
    from app.schemas.layout import LayoutOut, LegacySlotDefinition

    assert LegacySlotDefinition.model_validate("kaputt").key == ""
    out = LayoutOut(
        id=1,
        key="k",
        name="N",
        description=None,
        slots="not-a-list",  # type: ignore[arg-type]
        page_count=0,
        created_at="2026-01-01T00:00:00Z",
        updated_at="2026-01-01T00:00:00Z",
    )
    assert out.slots == []
    out2 = LayoutOut(
        id=1,
        key="k",
        name="N",
        description=None,
        slots=[
            "kaputt",
            {
                "key": "main",
                "label": "Main",
                "allowed_kinds": ["nope", ElementKind.TEXT],
                "allowed_component_ids": ["x", True, 0],
                "max_elements": -1,
            },
        ],  # type: ignore[list-item]
        page_count=0,
        created_at="2026-01-01T00:00:00Z",
        updated_at="2026-01-01T00:00:00Z",
    )
    assert len(out2.slots) == 1
    assert out2.slots[0].allowed_kinds == ["text"]
    assert out2.slots[0].allowed_component_ids is None
    assert out2.slots[0].max_elements is None


def test_legacy_malformed_collection_fields_do_not_break_writes(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    collection = Collection(
        key="legacy-writes",
        name="Legacy",
        fields=[
            "kaputt",
            {"label": "ohne key", "type": "text"},
            {"key": ["liste"], "label": "X", "type": "text"},
            {"key": "rel", "label": "Rel", "type": "relation", "options": "kaputt"},
            {"key": "title", "label": "Titel", "type": "text"},
        ],
    )
    db.add(collection)
    db.commit()
    db.refresh(collection)

    read = client.get(
        f"/api/v1/collections/{collection.id}", headers=admin_headers
    )
    assert read.status_code == 200, read.text

    # PATCH metadata and entries still work on legacy field data.
    patched = client.patch(
        f"/api/v1/collections/{collection.id}",
        headers=admin_headers,
        json={"name": "Neu"},
    )
    assert patched.status_code == 200, patched.text
    entry = client.post(
        f"/api/v1/collections/{collection.id}/entries",
        headers=admin_headers,
        json={"data": {"title": "Hallo"}},
    )
    assert entry.status_code == 201, entry.text
    listed = client.get(
        f"/api/v1/collections/{collection.id}/entries?sort=id:asc",
        headers=admin_headers,
    )
    assert listed.status_code == 200, listed.text

    top_level = Collection(key="legacy-top", name="Top", fields="kaputt")
    db.add(top_level)
    db.commit()
    db.refresh(top_level)
    assert (
        client.get(
            f"/api/v1/collections/{top_level.id}", headers=admin_headers
        ).status_code
        == 200
    )
    assert (
        client.get(
            f"/api/v1/collections/{top_level.id}/entries?sort=title:asc",
            headers=admin_headers,
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/collections/{top_level.id}/entries",
            headers=admin_headers,
            json={"data": {}},
        ).status_code
        == 201
    )


def test_bool_in_legacy_whitelist_does_not_block_component_delete(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    component = client.post(
        "/api/v1/components",
        headers=admin_headers,
        json={"key": "hero", "name": "Hero", "fields": []},
    ).json()
    layout = Layout(
        key="legacy-bool",
        name="Legacy",
        slots=[
            {
                "key": "main",
                "label": "Main",
                "allowed_kinds": ["component"],
                "allowed_component_ids": [True],
                "max_elements": None,
            }
        ],
    )
    db.add(layout)
    db.commit()
    response = client.delete(
        f"/api/v1/components/{component['id']}", headers=admin_headers
    )
    assert response.status_code == 204


def test_legacy_corrupt_field_metadata_never_causes_500(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    from app.models import Component, Media

    # Non-list fields and fields with missing keys/types/options.
    collection = Collection(
        key="legacy-corrupt",
        name="Legacy",
        fields=[
            "kaputt",
            {"label": "ohne key", "type": "text"},
            {"key": "title", "label": "Titel"},
            {
                "key": "rel",
                "label": "Rel",
                "type": "relation",
                "options": "kaputt",
            },
            {
                "key": "level",
                "label": "Level",
                "type": "select",
                "options": {"choices": "kaputt"},
            },
            {
                "key": "tags",
                "label": "Tags",
                "type": "multiselect",
                "options": {"choices": [5, "x", {"value": ["a"]}]},
            },
            {
                "key": "kind",
                "label": "Kind",
                "type": ["text"],
            },
        ],
    )
    db.add(collection)
    db.commit()
    db.refresh(collection)

    patched = client.patch(
        f"/api/v1/collections/{collection.id}",
        headers=admin_headers,
        json={"title_field": "title"},
    )
    assert patched.status_code == 422, patched.text

    # A relation field with invalid options: a non-null value must fail
    # validation cleanly (422), not crash.
    relation_only = Collection(
        key="legacy-relation",
        name="Relation",
        fields=[
            {
                "key": "rel",
                "label": "Rel",
                "type": "relation",
                "options": "kaputt",
            }
        ],
    )
    db.add(relation_only)
    db.commit()
    db.refresh(relation_only)
    broken_rel = client.post(
        f"/api/v1/collections/{relation_only.id}/entries",
        headers=admin_headers,
        json={"data": {"rel": 1}},
    )
    assert broken_rel.status_code == 422
    assert "Zielsammlung" in broken_rel.json()["detail"]
    assert (
        client.post(
            f"/api/v1/collections/{relation_only.id}/entries",
            headers=admin_headers,
            json={"data": {}},
        ).status_code
        == 201
    )

    # Entry writes with values for malformed relation/select fields return a
    # clean 422, never 500.
    for data in (
        {"title": "A", "rel": 1},
        {"title": "A", "level": "x"},
        {"title": "A", "tags": ["x"]},
    ):
        response = client.post(
            f"/api/v1/collections/{collection.id}/entries",
            headers=admin_headers,
            json={"data": data},
        )
        assert response.status_code == 422, (data, response.text)
        assert isinstance(response.json()["detail"], str)

    # References with non-list fields / missing keys must not crash deletes.
    media = Media(
        filename="legacy.png", content_type="image/png", size_bytes=1
    )
    db.add(media)
    db.commit()
    db.refresh(media)
    non_list = Collection(key="legacy-nonlist", name="NonList", fields=123)
    no_key = Collection(
        key="legacy-nokey",
        name="NoKey",
        fields=[{"label": "x", "type": "relation"}],
    )
    component = Component(
        key="legacy-comp", name="Comp", fields=[{"type": "media"}]
    )
    db.add_all([non_list, no_key, component])
    db.commit()

    assert (
        client.delete(
            f"/api/v1/collections/{non_list.id}", headers=admin_headers
        ).status_code
        == 204
    )
    assert (
        client.delete(
            f"/api/v1/collections/{no_key.id}", headers=admin_headers
        ).status_code
        == 204
    )
    assert (
        client.delete(
            f"/api/v1/media/{media.id}", headers=admin_headers
        ).status_code
        == 204
    )
