"""Regression tests for the Phase 3 review findings (pages/elements)."""
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import jwt
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.enums import ContentStatus, ElementKind
from app.models import (
    Collection,
    CollectionEntry,
    Component,
    Layout,
    Media,
    Page,
    PageElement,
)
from app.services.elements import (
    MAX_ELEMENT_RAW_HTML_LENGTH,
    check_layout_switch,
    ensure_component_allowed,
    validate_element_data,
    validate_element_write,
)
from app.services.fields import validate_field_value


def _slot(key="main", **extra):
    data = {
        "key": key,
        "label": key.title(),
        "allowed_kinds": [k.value for k in ElementKind],
        "allowed_component_ids": None,
        "max_elements": None,
    }
    data.update(extra)
    return data


def _layout(db: Session, slots=None, key="standard") -> Layout:
    layout = Layout(key=key, name=key.title(), slots=slots or [_slot()])
    db.add(layout)
    db.commit()
    db.refresh(layout)
    return layout


def _page(db: Session, layout: Layout, slug="start") -> Page:
    page = Page(title="Start", slug=slug, layout_id=layout.id, status=ContentStatus.DRAFT)
    db.add(page)
    db.commit()
    db.refresh(page)
    return page


def _element(db: Session, page: Page, kind=ElementKind.TEXT, data=None, slot="main", position=0) -> PageElement:
    element = PageElement(
        page_id=page.id,
        slot_key=slot,
        position=position,
        kind=kind,
        data=data if data is not None else {"html": "<p>x</p>"},
    )
    db.add(element)
    db.commit()
    db.refresh(element)
    return element


# --- Image link validation bypass ------------------------------------------------
@pytest.mark.parametrize(
    "link",
    [
        "/\\evil.example",
        "/\t/evil.example",
        "/\n/evil.example",
        "/\r/evil.example",
        "/\x00/evil.example",
        "/\x7f/evil.example",
        "//evil.example",
        "javascript:alert(1)",
        "relative/path",
    ],
)
def test_image_link_rejects_unsafe_values(db: Session, link: str) -> None:
    media = Media(filename="a.png", content_type="image/png", size_bytes=1)
    db.add(media)
    db.commit()
    db.refresh(media)
    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(
            db,
            ElementKind.IMAGE,
            {"media_id": media.id, "link": link},
        )
    assert exc_info.value.status_code == 422
    assert "Link" in exc_info.value.detail


def test_image_link_accepts_safe_values(db: Session) -> None:
    media = Media(filename="a.png", content_type="image/png", size_bytes=1)
    db.add(media)
    db.commit()
    db.refresh(media)
    for link in (
        "/kontakt",
        "/a/b?x=1#top",
        "#abschnitt",
        "https://example.org/x",
        "HTTP://EXAMPLE.ORG",
        "mailto:info@example.org",
    ):
        result = validate_element_data(
            db, ElementKind.IMAGE, {"media_id": media.id, "link": link}
        )
        assert result["link"] == link


# --- Collection element filter/sort references ------------------------------------
def _collection_with_fields(db: Session, fields: list[dict], key="courses") -> Collection:
    collection = Collection(key=key, name="Kurse", fields=fields)
    db.add(collection)
    db.commit()
    db.refresh(collection)
    return collection


def _field(key: str, ftype: str, **extra) -> dict:
    data = {"key": key, "label": key.title(), "type": ftype, "options": {}}
    data.update(extra)
    return data


def test_media_used_in_collection_filter_blocks_delete(
    client: TestClient, admin_headers, editor_headers, db: Session
) -> None:
    media = Media(filename="a.png", content_type="image/png", size_bytes=1)
    db.add(media)
    db.commit()
    db.refresh(media)
    collection = _collection_with_fields(
        db, [_field("title", "text"), _field("image", "media")]
    )
    layout = _layout(db)
    page = _page(db, layout, slug="filter-media")
    element = _element(
        db,
        page,
        kind=ElementKind.COLLECTION,
        data={
            "collection_id": collection.id,
            "filter": {"image": media.id},
            "sort": None,
            "limit": None,
            "display": None,
        },
    )
    blocked = client.delete(
        f"/api/v1/media/{media.id}", headers=editor_headers
    )
    assert blocked.status_code == 409
    detail = blocked.json()["detail"]
    assert f"Element {element.id}" in detail
    assert "Filter 'image'" in detail

    # A different media id in the filter does not block.
    other = Media(filename="b.png", content_type="image/png", size_bytes=1)
    db.add(other)
    db.commit()
    db.refresh(other)
    element.data = {
        "collection_id": collection.id,
        "filter": {"image": other.id},
    }
    db.commit()
    deleted = client.delete(
        f"/api/v1/media/{media.id}", headers=editor_headers
    )
    assert deleted.status_code == 204


def test_entry_used_in_collection_filter_blocks_delete(
    client: TestClient, admin_headers, editor_headers, db: Session
) -> None:
    locations = _collection_with_fields(
        db, [_field("name", "text")], key="locations"
    )
    courses = _collection_with_fields(
        db,
        [
            _field("title", "text"),
            _field(
                "location",
                "relation",
                options={"collection_id": locations.id, "multiple": False},
            ),
            _field(
                "locations",
                "relation",
                options={"collection_id": locations.id, "multiple": True},
            ),
        ],
        key="courses",
    )
    location = CollectionEntry(collection_id=locations.id, data={"name": "Berlin"})
    db.add(location)
    db.commit()
    db.refresh(location)
    layout = _layout(db)
    page = _page(db, layout, slug="filter-entry")
    single = _element(
        db,
        page,
        kind=ElementKind.COLLECTION,
        data={"collection_id": courses.id, "filter": {"location": location.id}},
    )
    blocked = client.delete(
        f"/api/v1/collections/{locations.id}/entries/{location.id}",
        headers=editor_headers,
    )
    assert blocked.status_code == 409
    assert f"Element {single.id}" in blocked.json()["detail"]
    assert "Filter 'location'" in blocked.json()["detail"]

    # Multiple relation filter value (list) blocks as well.
    single.data = {
        "collection_id": courses.id,
        "filter": {"locations": [location.id]},
    }
    db.commit()
    blocked_multi = client.delete(
        f"/api/v1/collections/{locations.id}/entries/{location.id}",
        headers=editor_headers,
    )
    assert blocked_multi.status_code == 409
    assert "Filter 'locations'" in blocked_multi.json()["detail"]

    # A relation filter pointing to another collection does not block.
    other_collection = _collection_with_fields(
        db, [_field("name", "text")], key="other"
    )
    unrelated_target = _collection_with_fields(
        db, [_field("name", "text")], key="unrelated-target"
    )
    unrelated_field_collection = _collection_with_fields(
        db,
        [
            _field("name", "text"),
            _field(
                "target",
                "relation",
                options={"collection_id": unrelated_target.id},
            ),
        ],
        key="other-relation",
    )
    single.data = {
        "collection_id": unrelated_field_collection.id,
        "filter": {"name": "Berlin"},
    }
    db.commit()
    deleted = client.delete(
        f"/api/v1/collections/{locations.id}/entries/{location.id}",
        headers=editor_headers,
    )
    assert deleted.status_code == 204


def test_entry_filter_reference_guard_tolerates_corrupt_filter(
    client: TestClient, admin_headers, editor_headers, db: Session
) -> None:
    locations = _collection_with_fields(
        db, [_field("name", "text")], key="corrupt-loc"
    )
    courses = _collection_with_fields(
        db,
        [
            _field("title", "text"),
            _field(
                "location",
                "relation",
                options={"collection_id": locations.id},
            ),
        ],
        key="corrupt-courses",
    )
    location = CollectionEntry(collection_id=locations.id, data={"name": "Berlin"})
    db.add(location)
    db.commit()
    db.refresh(location)
    layout = _layout(db)
    page = _page(db, layout, slug="corrupt-entry-filter")
    _element(
        db,
        page,
        kind=ElementKind.COLLECTION,
        data={"collection_id": courses.id, "filter": "kaputt"},
    )
    # Non-dict filter is tolerated (no crash) and does not block.
    deleted = client.delete(
        f"/api/v1/collections/{locations.id}/entries/{location.id}",
        headers=editor_headers,
    )
    assert deleted.status_code == 204


def test_collection_schema_evolution_protects_filter_and_sort(
    client: TestClient, admin_headers, db: Session
) -> None:
    choices = [
        {"value": "beginner", "label": "Anfänger"},
        {"value": "pro", "label": "Profi"},
    ]
    collection = _collection_with_fields(
        db,
        [
            _field("title", "text"),
            _field("level", "select", options={"choices": choices}),
            _field("price", "number"),
        ],
    )
    layout = _layout(db)
    page = _page(db, layout, slug="schema-filter")
    _element(
        db,
        page,
        kind=ElementKind.COLLECTION,
        data={
            "collection_id": collection.id,
            "filter": {"level": "beginner"},
            "sort": "price:asc",
        },
    )
    base_fields = [
        _field("title", "text"),
        _field("level", "select", options={"choices": choices}),
        _field("price", "number"),
    ]

    # Removing the filtered field (level) -> 409 naming page/element.
    removed = client.patch(
        f"/api/v1/collections/{collection.id}",
        headers=admin_headers,
        json={"fields": [base_fields[0], base_fields[2]]},
    )
    assert removed.status_code == 409, removed.text
    assert "filtert" in removed.json()["detail"]
    assert "Element" in removed.json()["detail"]

    # Removing the sorted field (price) -> 409 naming page/element.
    sorted_removed = client.patch(
        f"/api/v1/collections/{collection.id}",
        headers=admin_headers,
        json={"fields": base_fields[:2]},
    )
    assert sorted_removed.status_code == 409, sorted_removed.text
    assert "sortiert" in sorted_removed.json()["detail"]

    # Removing a choice used by the filter -> 409.
    without_beginner = [c for c in choices if c["value"] != "beginner"]
    choice_removed = client.patch(
        f"/api/v1/collections/{collection.id}",
        headers=admin_headers,
        json={
            "fields": [
                _field("title", "text"),
                _field("level", "select", options={"choices": without_beginner}),
                _field("price", "number"),
            ]
        },
    )
    assert choice_removed.status_code == 409
    assert "Schemaänderung" in choice_removed.json()["detail"]
    assert "Element" in choice_removed.json()["detail"]

    # Removing an unrelated field is allowed (non-string filter keys in
    # corrupt legacy data are ignored).
    unrelated = _collection_with_fields(
        db,
        [_field("title", "text"), _field("unused", "text")],
        key="unrelated",
    )
    layout2 = _layout(db, key="second")
    page2 = _page(db, layout2, slug="schema-unrelated")
    _element(
        db,
        page2,
        kind=ElementKind.COLLECTION,
        data={
            "collection_id": unrelated.id,
            "filter": {"title": "x"},
            "sort": "id:asc",
        },
    )
    allowed = client.patch(
        f"/api/v1/collections/{unrelated.id}",
        headers=admin_headers,
        json={"fields": [_field("title", "text")]},
    )
    assert allowed.status_code == 200, allowed.text


def test_collection_filter_reference_guards_tolerate_corrupt_elements(
    client: TestClient, admin_headers, db: Session
) -> None:
    media = Media(filename="a.png", content_type="image/png", size_bytes=1)
    collection = _collection_with_fields(
        db, [_field("image", "media")], key="corrupt-filter"
    )
    layout = _layout(db)
    page = _page(db, layout, slug="corrupt-filter")
    _element(
        db,
        page,
        kind=ElementKind.COLLECTION,
        data={
            "collection_id": collection.id,
            "filter": {"image": True},
            "sort": 5,
        },
    )
    _element(
        db,
        page,
        kind=ElementKind.COLLECTION,
        data={"collection_id": collection.id, "filter": "kaputt"},
        position=1,
    )
    _element(
        db,
        page,
        kind=ElementKind.COLLECTION,
        data={"collection_id": collection.id, "filter": {"image": [media.id]}},
        position=2,
    )
    # Non-dict filter with relation fields on the collection.
    relation_collection = _collection_with_fields(
        db, [_field("other", "relation", options={"collection_id": collection.id})],
        key="non-dict-filter",
    )
    _element(
        db,
        page,
        kind=ElementKind.COLLECTION,
        data={"collection_id": relation_collection.id, "filter": "kaputt"},
        position=3,
    )
    db.add(media)
    db.commit()
    db.refresh(media)
    assert (
        client.delete(
            f"/api/v1/collections/{collection.id}", headers=admin_headers
        ).status_code
        == 409
    )
    assert (
        client.delete(f"/api/v1/media/{media.id}", headers=admin_headers).status_code
        == 204
    )


# --- Empty component whitelist means all -------------------------------------------
def test_empty_component_whitelist_allows_all_components(db: Session) -> None:
    component = Component(key="hero", name="Hero", fields=[])
    db.add(component)
    db.commit()
    db.refresh(component)
    layout = _layout(
        db,
        slots=[_slot("main", allowed_kinds=["component"], allowed_component_ids=[])],
    )
    page = _page(db, layout)
    result = validate_element_write(
        db,
        page,
        layout,
        "main",
        ElementKind.COMPONENT,
        {"component_id": component.id, "data": {}},
    )
    assert result == {"component_id": component.id, "data": {}}
    # Only invalid legacy entries -> treated like "all".
    assert ensure_component_allowed is not None
    layout.slots = [_slot("main", allowed_kinds=["component"], allowed_component_ids=["x", True])]
    db.commit()
    check_layout_switch(db, page, layout)


# --- Corrupt legacy field definitions -> clean 422, never 500 ----------------------
def test_corrupt_legacy_fields_return_422_not_500(db: Session) -> None:
    media = Media(filename="a.png", content_type="image/png", size_bytes=1)
    db.add(media)
    db.commit()
    db.refresh(media)
    collection = _collection_with_fields(
        db,
        [
            _field("weird", "weird_type"),
            _field("price", "number", options={"min": "bad", "max": "x"}),
            _field("text", "text", options={"max_length": "bad"}),
            _field(
                "tags",
                "multiselect",
                options={"choices": [{"value": "a", "label": "A"}], "min_items": "x", "max_items": "y"},
            ),
            _field("image", "media"),
        ],
        key="corrupt-fields",
    )
    layout = _layout(db)
    page = _page(db, layout, slug="corrupt-fields")
    # Filter on an unknown field type -> 422.
    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(
            db,
            ElementKind.COLLECTION,
            {"collection_id": collection.id, "filter": {"weird": "x"}},
        )
    assert exc_info.value.status_code == 422
    assert "Unbekanntes Filterfeld" in exc_info.value.detail

    # Corrupt numeric/text/multiselect options do not crash validation.
    assert validate_field_value(db, collection.fields[1], 5) == 5
    assert validate_field_value(db, collection.fields[2], "hello") == "hello"
    assert validate_field_value(db, collection.fields[3], ["a"]) == ["a"]
    assert validate_field_value(db, collection.fields[4], media.id) == media.id

    # Unknown type passed directly to validate_field_value -> 422.
    with pytest.raises(HTTPException) as exc_info:
        validate_field_value(db, collection.fields[0], "x")
    assert exc_info.value.status_code == 422
    assert "Unbekannter Feldtyp" in exc_info.value.detail

    # Oversized filter values are rejected.
    with pytest.raises(HTTPException) as exc_info:
        validate_field_value(db, collection.fields[2], "x" * 10_001)
    assert exc_info.value.status_code == 422
    assert "10000 Zeichen" in exc_info.value.detail
    with pytest.raises(HTTPException) as exc_info:
        validate_field_value(db, collection.fields[3], ["a"] * 101)
    assert exc_info.value.status_code == 422
    assert "100 Werte" in exc_info.value.detail

    # Non-numeric min/max options are ignored instead of crashing comparisons.
    with pytest.raises(HTTPException) as exc_info:
        validate_field_value(db, collection.fields[1], "abc")
    assert exc_info.value.status_code == 422


def test_component_with_reserved_legacy_field_key_is_ignored(db: Session) -> None:
    component = Component(
        key="legacy-comp",
        name="Legacy",
        fields=[
            _field("model_dump", "text"),
            _field("heading", "text"),
        ],
    )
    db.add(component)
    db.commit()
    db.refresh(component)
    layout = _layout(db)
    page = _page(db, layout, slug="legacy-comp")
    result = validate_element_data(
        db,
        ElementKind.COMPONENT,
        {"component_id": component.id, "data": {"heading": "Hi"}},
    )
    assert result["data"] == {"heading": "Hi"}


def test_raw_html_length_cap(db: Session) -> None:
    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(
            db, ElementKind.TEXT, {"html": "x" * (MAX_ELEMENT_RAW_HTML_LENGTH + 1)}
        )
    assert exc_info.value.status_code == 422
    assert "Zeichen" in exc_info.value.detail


def test_long_sort_string_is_rejected(db: Session) -> None:
    collection = _collection_with_fields(db, [_field("title", "text")])
    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(
            db,
            ElementKind.COLLECTION,
            {"collection_id": collection.id, "sort": "x" * 300 + ":asc"},
        )
    assert exc_info.value.status_code == 422
    assert "zu lang" in exc_info.value.detail


# --- Preview token requires exp/iat -----------------------------------------------
def test_preview_token_requires_exp_and_iat(client: TestClient) -> None:
    from app.core.security import decode_preview_token

    settings = get_settings()
    now = datetime.now(timezone.utc)
    missing_exp = jwt.encode(
        {"type": "preview", "page_id": 1, "iat": now},
        settings.secret_key,
        algorithm=settings.algorithm,
    )
    missing_iat = jwt.encode(
        {"type": "preview", "page_id": 1, "exp": now + timedelta(minutes=5)},
        settings.secret_key,
        algorithm=settings.algorithm,
    )
    for token in (missing_exp, missing_iat):
        with pytest.raises(jwt.PyJWTError):
            decode_preview_token(token)


# --- Flush-time IntegrityError -> 409 ----------------------------------------------
def test_flush_integrity_error_maps_to_409(
    client: TestClient, editor_headers, admin_headers, db: Session
) -> None:
    from tests import conftest

    layout = _layout(db)
    page = _page(db, layout, slug="flush-race")
    first = _element(db, page, kind=ElementKind.TEXT, position=0)

    original_factory = conftest.TestingSessionLocal

    class FlushFailingSession:
        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, name):
            return getattr(self._inner, name)

        def flush(self, *args, **kwargs):
            raise IntegrityError("stmt", {}, Exception("race"))

        def commit(self):
            return self._inner.commit()

        def rollback(self):
            return self._inner.rollback()

        def close(self):
            return self._inner.close()

    for method, url, payload in (
        (
            "post",
            f"/api/v1/pages/{page.id}/elements",
            {"slot_key": "main", "kind": "text", "data": {"html": "<p>x</p>"}},
        ),
        (
            "patch",
            f"/api/v1/pages/{page.id}/elements/{first.id}",
            {"position": 0},
        ),
        (
            "delete",
            f"/api/v1/pages/{page.id}/elements/{first.id}",
            None,
        ),
        (
            "post",
            f"/api/v1/pages/{page.id}/elements/reorder",
            {"slot_key": "main", "element_ids": [first.id]},
        ),
    ):
        with patch.object(
            conftest,
            "TestingSessionLocal",
            side_effect=lambda: FlushFailingSession(original_factory()),
        ):
            if payload is None:
                response = getattr(client, method)(url, headers=editor_headers)
            else:
                response = getattr(client, method)(
                    url, headers=editor_headers, json=payload
                )
        assert response.status_code == 409, (method, url, response.text)
        assert "konnte nicht" in response.json()["detail"] or "Reihenfolge" in response.json()["detail"]


def test_unhashable_legacy_field_type_never_causes_500(
    client: TestClient, editor_headers, admin_headers, db: Session
) -> None:
    collection = _collection_with_fields(
        db,
        [
            _field("bad_list", "text"),
            _field("bad_dict", "text"),
            _field("title", "text"),
        ],
        key="unhashable-types",
    )
    # Simulate corrupt legacy rows directly.
    collection.fields = [
        {"key": "bad_list", "label": "Bad", "type": ["text"], "options": {}},
        {"key": "bad_dict", "label": "Bad2", "type": {"x": 1}, "options": {}},
        {"key": "title", "label": "Titel", "type": "text", "options": {}},
    ]
    db.add(collection)
    db.commit()
    db.refresh(collection)

    layout = _layout(db)
    page = _page(db, layout, slug="unhashable")
    url = f"/api/v1/pages/{page.id}/elements"

    # Corrupt type in filter map is ignored -> "Unbekanntes Filterfeld" (422).
    response = client.post(
        url,
        headers=editor_headers,
        json={
            "slot_key": "main",
            "kind": "collection",
            "data": {
                "collection_id": collection.id,
                "filter": {"bad_list": "x"},
            },
        },
    )
    assert response.status_code == 422
    assert "Unbekanntes Filterfeld" in response.json()["detail"]

    # Valid field still works.
    ok = client.post(
        url,
        headers=editor_headers,
        json={
            "slot_key": "main",
            "kind": "collection",
            "data": {
                "collection_id": collection.id,
                "filter": {"title": "Hallo"},
            },
        },
    )
    assert ok.status_code == 201, ok.text

    # validate_field_value with list/dict type -> 422.
    for bad_field in (
        {"key": "bad_list", "type": ["text"], "options": {}},
        {"key": "bad_dict", "type": {"x": 1}, "options": {}},
    ):
        with pytest.raises(HTTPException) as exc_info:
            validate_field_value(db, bad_field, "x")
        assert exc_info.value.status_code == 422
        assert "Unbekannter Feldtyp" in exc_info.value.detail

    # Missing key on media/relation field does not raise KeyError.
    with pytest.raises(HTTPException) as exc_info:
        validate_field_value(db, {"type": "media", "options": {}}, 999999)
    assert exc_info.value.status_code == 422
    assert "Medium" in exc_info.value.detail
    with pytest.raises(HTTPException) as exc_info:
        validate_field_value(
            db,
            {"type": "relation", "options": {"collection_id": 1}},
            999999,
        )
    assert exc_info.value.status_code == 422
    assert "Zielsammlung" in exc_info.value.detail


def test_whitelist_ignores_invalid_legacy_component_ids(db: Session) -> None:
    component = Component(key="hero-wl", name="Hero", fields=[])
    db.add(component)
    db.commit()
    db.refresh(component)
    layout = _layout(db)
    page = _page(db, layout)
    for raw_ids in ([0], [-1], [2_147_483_648], [0, -5, 2_147_483_648]):
        layout.slots = [
            _slot("main", allowed_kinds=["component"], allowed_component_ids=raw_ids)
        ]
        db.commit()
        result = validate_element_write(
            db,
            page,
            layout,
            "main",
            ElementKind.COMPONENT,
            {"component_id": component.id, "data": {}},
        )
        assert result["component_id"] == component.id


def test_legacy_reserved_key_does_not_block_entry_updates(
    client: TestClient, editor_headers, db: Session
) -> None:
    collection = Collection(
        key="legacy-reserved",
        name="Legacy",
        fields=[
            {"key": "model_dump", "label": "Alt", "type": "text", "options": {}},
            {"key": "title", "label": "Titel", "type": "text", "options": {}},
        ],
    )
    db.add(collection)
    db.commit()
    db.refresh(collection)
    entry = CollectionEntry(
        collection_id=collection.id,
        data={"title": "Alt", "model_dump": "legacy"},
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)

    updated = client.patch(
        f"/api/v1/collections/{collection.id}/entries/{entry.id}",
        headers=editor_headers,
        json={"data": {"title": "Neu"}},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["data"] == {"title": "Neu"}

    # A genuinely unknown key is still rejected.
    unknown = client.patch(
        f"/api/v1/collections/{collection.id}/entries/{entry.id}",
        headers=editor_headers,
        json={"data": {"bogus": 1}},
    )
    assert unknown.status_code == 422
    assert "bogus" in unknown.json()["detail"]


def test_collection_schema_evolution_protects_retyped_filter_and_sort(
    client: TestClient, admin_headers, db: Session
) -> None:
    collection = _collection_with_fields(
        db,
        [_field("title", "text"), _field("price", "number")],
        key="retype",
    )
    layout = _layout(db)
    page = _page(db, layout, slug="retype")
    _element(
        db,
        page,
        kind=ElementKind.COLLECTION,
        data={
            "collection_id": collection.id,
            "filter": {"title": "x"},
            "sort": "price:asc",
        },
    )

    # Retyping the sorted field -> 409.
    sort_retyped = client.patch(
        f"/api/v1/collections/{collection.id}",
        headers=admin_headers,
        json={"fields": [_field("title", "text"), _field("price", "text")]},
    )
    assert sort_retyped.status_code == 409, sort_retyped.text
    assert "sortiert" in sort_retyped.json()["detail"]

    # Retyping the filtered field -> 409.
    filter_retyped = client.patch(
        f"/api/v1/collections/{collection.id}",
        headers=admin_headers,
        json={
            "fields": [
                _field("title", "textarea"),
                _field("price", "number"),
            ]
        },
    )
    assert filter_retyped.status_code == 409, filter_retyped.text
    assert "filtert" in filter_retyped.json()["detail"]


def test_collection_schema_change_ignores_unknown_legacy_filter_key(
    client: TestClient, admin_headers, db: Session
) -> None:
    collection = _collection_with_fields(
        db,
        [_field("title", "text"), _field("unused", "text")],
        key="ghost-filter",
    )
    layout = _layout(db)
    page = _page(db, layout, slug="ghost-filter")
    _element(
        db,
        page,
        kind=ElementKind.COLLECTION,
        data={
            "collection_id": collection.id,
            "filter": {"ghost": "x", "title": "Hallo"},
            "sort": "unknown_legacy:asc",
        },
    )
    # Unknown legacy filter/sort keys never existed in the schema -> ignored.
    allowed = client.patch(
        f"/api/v1/collections/{collection.id}",
        headers=admin_headers,
        json={"fields": [_field("title", "text")]},
    )
    assert allowed.status_code == 200, allowed.text
