"""Page and page element endpoint tests: CRUD, constraints, publish, preview."""
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import create_preview_token, decode_preview_token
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

ALL_KINDS = [kind.value for kind in ElementKind]


def _field(key: str, ftype: str, **extra) -> dict:
    data = {"key": key, "label": key.title(), "type": ftype}
    data.update(extra)
    return data


def _slot(key: str = "main", **extra) -> dict:
    data = {
        "key": key,
        "label": key.title(),
        "allowed_kinds": list(ALL_KINDS),
        "allowed_component_ids": None,
        "max_elements": None,
    }
    data.update(extra)
    return data


def _create_layout(
    client: TestClient,
    headers: dict[str, str],
    key: str = "standard",
    slots: list[dict] | None = None,
) -> dict:
    response = client.post(
        "/api/v1/layouts",
        headers=headers,
        json={
            "key": key,
            "name": key.title(),
            "slots": slots if slots is not None else [_slot()],
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _media_row(db: Session, filename: str = "a.png") -> Media:
    media = Media(filename=filename, content_type="image/png", size_bytes=1)
    db.add(media)
    db.commit()
    db.refresh(media)
    return media


def _create_page(
    client: TestClient,
    headers: dict[str, str],
    layout_id: int,
    title: str = "Start",
    slug: str = "start",
    **extra,
):
    payload = {"title": title, "slug": slug, "layout_id": layout_id}
    payload.update(extra)
    return client.post("/api/v1/pages", headers=headers, json=payload)


def _create_page_ok(
    client: TestClient,
    headers: dict[str, str],
    layout_id: int,
    title: str = "Start",
    slug: str = "start",
    **extra,
) -> dict:
    response = _create_page(
        client, headers, layout_id, title=title, slug=slug, **extra
    )
    assert response.status_code == 201, response.text
    return response.json()


def _add_element(
    client: TestClient,
    headers: dict[str, str],
    page_id: int,
    slot_key: str = "main",
    kind: str = "text",
    data: dict | None = None,
    position: int | None = None,
):
    payload: dict = {
        "slot_key": slot_key,
        "kind": kind,
        "data": data if data is not None else {"html": "<p>x</p>"},
    }
    if position is not None:
        payload["position"] = position
    return client.post(
        f"/api/v1/pages/{page_id}/elements", headers=headers, json=payload
    )


def _create_component_row(
    db: Session,
    key: str = "hero",
    fields: list[dict] | None = None,
) -> Component:
    component = Component(
        key=key,
        name=key.title(),
        fields=fields
        if fields is not None
        else [
            _field("heading", "text", required=True),
            _field("body", "richtext"),
        ],
    )
    db.add(component)
    db.commit()
    db.refresh(component)
    return component


def _create_collection_row(
    db: Session,
    key: str = "courses",
    fields: list[dict] | None = None,
) -> Collection:
    collection = Collection(
        key=key,
        name=key.title(),
        fields=fields
        if fields is not None
        else [
            _field("title", "text"),
            _field("price", "number"),
            _field("image", "media"),
        ],
    )
    db.add(collection)
    db.commit()
    db.refresh(collection)
    return collection


def _create_entry_row(
    db: Session,
    collection: Collection,
    status: ContentStatus = ContentStatus.PUBLISHED,
    data: dict | None = None,
) -> CollectionEntry:
    entry = CollectionEntry(
        collection_id=collection.id,
        status=status,
        data=data if data is not None else {"title": "Kurs"},
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


def _page_row(
    db: Session,
    layout: Layout,
    title: str = "Start",
    slug: str = "start",
    status: ContentStatus = ContentStatus.DRAFT,
) -> Page:
    page = Page(
        title=title,
        slug=slug,
        layout_id=layout.id,
        status=status,
    )
    db.add(page)
    db.commit()
    db.refresh(page)
    return page


def _layout_row(
    db: Session, slots: list | None = None, key: str = "rowlayout"
) -> Layout:
    layout = Layout(
        key=key,
        name=key.title(),
        slots=slots if slots is not None else [_slot()],
    )
    db.add(layout)
    db.commit()
    db.refresh(layout)
    return layout


def _element_row(
    db: Session,
    page: Page,
    slot_key: str = "main",
    kind: ElementKind = ElementKind.TEXT,
    data: dict | None = None,
    position: int = 0,
) -> PageElement:
    element = PageElement(
        page_id=page.id,
        slot_key=slot_key,
        position=position,
        kind=kind,
        data=data if data is not None else {"html": "<p>x</p>"},
    )
    db.add(element)
    db.commit()
    db.refresh(element)
    return element


class _CommitFailingSession:
    """Session proxy whose commit always raises IntegrityError."""

    def __init__(self, inner):
        self._inner = inner

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def commit(self):
        from sqlalchemy.exc import IntegrityError

        raise IntegrityError("stmt", {}, Exception("race"))

    def rollback(self):
        return self._inner.rollback()

    def close(self):
        return self._inner.close()


def _failing_commit_patch():
    from tests import conftest

    original_factory = conftest.TestingSessionLocal
    return patch.object(
        conftest,
        "TestingSessionLocal",
        side_effect=lambda: _CommitFailingSession(original_factory()),
    )


# --- Auth & roles -------------------------------------------------------------


def test_pages_auth_and_roles(
    client: TestClient,
    admin_headers: dict[str, str],
    editor_headers: dict[str, str],
    db: Session,
) -> None:
    layout = _create_layout(client, admin_headers)

    # 401 unauthenticated on every route.
    assert client.get("/api/v1/pages").status_code == 401
    assert (
        client.post(
            "/api/v1/pages",
            json={"title": "X", "slug": "x", "layout_id": layout["id"]},
        ).status_code
        == 401
    )
    assert client.get("/api/v1/pages/1").status_code == 401
    assert (
        client.patch("/api/v1/pages/1", json={"title": "X"}).status_code == 401
    )
    assert client.delete("/api/v1/pages/1").status_code == 401
    assert (
        client.post(
            "/api/v1/pages/1/elements",
            json={"slot_key": "main", "kind": "text", "data": {"html": "<p>x</p>"}},
        ).status_code
        == 401
    )
    assert (
        client.patch(
            "/api/v1/pages/1/elements/1", json={"data": {"html": "<p>y</p>"}}
        ).status_code
        == 401
    )
    assert client.delete("/api/v1/pages/1/elements/1").status_code == 401
    assert (
        client.post(
            "/api/v1/pages/1/elements/reorder",
            json={"slot_key": "main", "element_ids": []},
        ).status_code
        == 401
    )
    assert client.post("/api/v1/pages/1/preview-token").status_code == 401

    # Editors are allowed for every page/element route (no 403).
    created = _create_page(client, editor_headers, layout["id"])
    assert created.status_code == 201, created.text
    page_id = created.json()["id"]
    assert client.get("/api/v1/pages", headers=editor_headers).status_code == 200
    assert (
        client.get(f"/api/v1/pages/{page_id}", headers=editor_headers).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/v1/pages/{page_id}",
            headers=editor_headers,
            json={"title": "Neu"},
        ).status_code
        == 200
    )
    element = _add_element(client, editor_headers, page_id)
    assert element.status_code == 201, element.text
    element_id = element.json()["id"]
    assert (
        client.patch(
            f"/api/v1/pages/{page_id}/elements/{element_id}",
            headers=editor_headers,
            json={"data": {"html": "<p>neu</p>"}},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/pages/{page_id}/elements/reorder",
            headers=editor_headers,
            json={"slot_key": "main", "element_ids": [element_id]},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/pages/{page_id}/preview-token", headers=editor_headers
        ).status_code
        == 200
    )
    assert (
        client.delete(
            f"/api/v1/pages/{page_id}/elements/{element_id}",
            headers=editor_headers,
        ).status_code
        == 204
    )
    assert (
        client.delete(f"/api/v1/pages/{page_id}", headers=editor_headers).status_code
        == 204
    )

    # Admins are allowed as well.
    admin_created = _create_page(client, admin_headers, layout["id"], slug="admin")
    assert admin_created.status_code == 201
    admin_page_id = admin_created.json()["id"]
    assert (
        client.post(
            f"/api/v1/pages/{admin_page_id}/preview-token", headers=admin_headers
        ).status_code
        == 200
    )
    admin_element = _add_element(client, admin_headers, admin_page_id)
    assert admin_element.status_code == 201
    assert (
        client.patch(
            f"/api/v1/pages/{admin_page_id}/elements/{admin_element.json()['id']}",
            headers=admin_headers,
            json={"position": 0},
        ).status_code
        == 200
    )


# --- List ---------------------------------------------------------------------


def test_list_pages_filters_search_pagination(
    client: TestClient, admin_headers: dict[str, str], editor_headers: dict[str, str]
) -> None:
    first_layout = _create_layout(client, admin_headers, key="first")
    second_layout = _create_layout(client, admin_headers, key="second")
    pages = []
    for title, slug, layout, status in [
        ("Alpha Seite", "alpha", first_layout, "draft"),
        ("Beta Seite", "beta", first_layout, "published"),
        ("Gamma 100%_Test", "gamma-100", second_layout, "published"),
    ]:
        pages.append(
            _create_page_ok(
                client,
                editor_headers,
                layout["id"],
                title=title,
                slug=slug,
                status=status,
            )
        )

    # List responses contain no elements and are ordered by id asc.
    listing = client.get("/api/v1/pages", headers=editor_headers)
    assert listing.status_code == 200
    items = listing.json()
    assert [item["id"] for item in items] == [p["id"] for p in pages]
    assert all("elements" not in item for item in items)

    # Status filter.
    published = client.get(
        "/api/v1/pages?status=published", headers=editor_headers
    ).json()
    assert [item["id"] for item in published] == [pages[1]["id"], pages[2]["id"]]
    draft = client.get("/api/v1/pages?status=draft", headers=editor_headers).json()
    assert [item["id"] for item in draft] == [pages[0]["id"]]
    assert (
        client.get("/api/v1/pages?status=bogus", headers=editor_headers).status_code
        == 422
    )

    # Layout filter.
    by_layout = client.get(
        f"/api/v1/pages?layout_id={second_layout['id']}", headers=editor_headers
    ).json()
    assert [item["id"] for item in by_layout] == [pages[2]["id"]]

    # Search on title and slug (case-insensitive).
    by_title = client.get("/api/v1/pages?q=beta", headers=editor_headers).json()
    assert [item["id"] for item in by_title] == [pages[1]["id"]]
    by_slug = client.get("/api/v1/pages?q=ALPHA", headers=editor_headers).json()
    assert [item["id"] for item in by_slug] == [pages[0]["id"]]

    # LIKE wildcards are matched literally.
    literal = client.get(
        "/api/v1/pages?q=100%25_", headers=editor_headers
    ).json()
    assert [item["id"] for item in literal] == [pages[2]["id"]]
    wildcard = client.get("/api/v1/pages?q=%25", headers=editor_headers).json()
    assert [item["id"] for item in wildcard] == [pages[2]["id"]]
    underscore = client.get("/api/v1/pages?q=_", headers=editor_headers).json()
    assert [item["id"] for item in underscore] == [pages[2]["id"]]
    # Backslash escaping does not error and matches nothing.
    assert (
        client.get("/api/v1/pages?q=%5C", headers=editor_headers).json() == []
    )

    # Pagination.
    paged = client.get("/api/v1/pages?limit=1&offset=1", headers=editor_headers)
    assert [item["id"] for item in paged.json()] == [pages[1]["id"]]
    assert client.get("/api/v1/pages?limit=0", headers=editor_headers).status_code == 422
    assert (
        client.get(
            "/api/v1/pages?offset=2147483648", headers=editor_headers
        ).status_code
        == 422
    )


# --- Create -------------------------------------------------------------------


def test_create_page_minimal_and_normalization(
    client: TestClient, editor_headers: dict[str, str],
    admin_headers: dict[str, str], db: Session, editor
) -> None:
    layout = _create_layout(client, admin_headers)
    response = _create_page(
        client,
        editor_headers,
        layout["id"],
        title="  Über Uns  ",
        slug="  Über Uns & Mehr!  ",
        meta_title="  Meta Titel  ",
        meta_description="   ",
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["title"] == "Über Uns"
    assert body["slug"] == "ueber-uns-mehr"
    assert body["status"] == "draft"
    assert body["published_at"] is None
    assert body["meta_title"] == "Meta Titel"
    assert body["meta_description"] is None
    assert body["og_image_id"] is None
    assert body["elements"] == []
    assert body["layout_id"] == layout["id"]

    db.expire_all()
    row = db.get(Page, body["id"])
    assert row is not None
    assert row.updated_by_id == editor.id

    # Explicit published status sets published_at; og_image is accepted.
    media = _media_row(db)
    published = _create_page_ok(
        client,
        editor_headers,
        layout["id"],
        title="Live",
        slug="Live Seite",
        status="published",
        og_image_id=media.id,
    )
    assert published["status"] == "published"
    assert published["published_at"] is not None
    assert published["og_image_id"] == media.id


def test_create_page_validation_and_conflicts(
    client: TestClient, editor_headers: dict[str, str],
    admin_headers: dict[str, str], db: Session
) -> None:
    layout = _create_layout(client, admin_headers)
    _create_page_ok(client, editor_headers, layout["id"], slug="existing")

    # Empty slug after slugify -> 422.
    empty = _create_page(client, editor_headers, layout["id"], slug="!!!")
    assert empty.status_code == 422
    assert empty.json()["detail"] == "Der Slug darf nicht leer sein."

    # Duplicate slug -> 409.
    duplicate = _create_page(client, editor_headers, layout["id"], slug="Existing")
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"] == "Der Slug 'existing' wird bereits verwendet."

    # Non-existent layout -> 422.
    missing_layout = _create_page(client, editor_headers, 9999)
    assert missing_layout.status_code == 422
    assert (
        missing_layout.json()["detail"]
        == "Layout mit der ID 9999 existiert nicht."
    )

    # Non-existent og_image -> 422.
    missing_media = _create_page(
        client, editor_headers, layout["id"], slug="ok", og_image_id=9999
    )
    assert missing_media.status_code == 422
    assert (
        missing_media.json()["detail"]
        == "Medium mit der ID 9999 existiert nicht."
    )

    # Blank title -> 422.
    blank = _create_page(client, editor_headers, layout["id"], slug="ok", title="   ")
    assert blank.status_code == 422

    # Extra field -> 422.
    extra = _create_page(client, editor_headers, layout["id"], slug="ok", nope=1)
    assert extra.status_code == 422

    # ID in payload (extra) -> 422.
    with_id = _create_page(client, editor_headers, layout["id"], slug="ok", id=1)
    assert with_id.status_code == 422

    # Huge layout id -> 422.
    huge = _create_page(client, editor_headers, 2_147_483_648)
    assert huge.status_code == 422


def test_create_page_integrity_error_is_409(
    client: TestClient, editor_headers: dict[str, str], admin_headers: dict[str, str]
) -> None:
    layout = _create_layout(client, admin_headers)
    with _failing_commit_patch():
        response = _create_page(client, editor_headers, layout["id"], slug="race")
    assert response.status_code == 409
    assert response.json()["detail"] == "Der Slug 'race' wird bereits verwendet."


# --- Read ---------------------------------------------------------------------


def test_read_page_detail_and_ordering(
    client: TestClient, editor_headers: dict[str, str],
    admin_headers: dict[str, str], db: Session
) -> None:
    layout = _create_layout(
        client,
        admin_headers,
        slots=[_slot("main"), _slot("sidebar"), _slot("footer")],
    )
    page = _create_page_ok(client, editor_headers, layout["id"])
    page_id = page["id"]

    # Empty page detail.
    read_empty = client.get(f"/api/v1/pages/{page_id}", headers=editor_headers)
    assert read_empty.status_code == 200
    assert read_empty.json()["elements"] == []

    # Insert elements in mixed slots/positions via DB to verify sorting.
    layout_row = db.get(Layout, layout["id"])
    page_row = db.get(Page, page_id)
    assert layout_row is not None and page_row is not None
    footer = _element_row(db, page_row, "footer", position=0)
    main_b = _element_row(db, page_row, "main", position=1)
    main_a = _element_row(db, page_row, "main", position=0)
    sidebar = _element_row(db, page_row, "sidebar", position=0)

    response = client.get(f"/api/v1/pages/{page_id}", headers=editor_headers)
    assert response.status_code == 200
    body = response.json()
    assert [el["id"] for el in body["elements"]] == [
        main_a.id,
        main_b.id,
        sidebar.id,
        footer.id,
    ]
    assert all(el["page_id"] == page_id for el in body["elements"])

    # Missing page -> 404.
    missing = client.get("/api/v1/pages/9999", headers=editor_headers)
    assert missing.status_code == 404
    assert (
        missing.json()["detail"]
        == "Seite mit der ID 9999 wurde nicht gefunden."
    )

    # Huge ID -> 422.
    assert (
        client.get("/api/v1/pages/2147483648", headers=editor_headers).status_code
        == 422
    )


def test_read_page_with_legacy_layout_slots(
    client: TestClient, editor_headers: dict[str, str], db: Session
) -> None:
    layout = _layout_row(db, slots=[{"key": "main"}, {"weird": 1}], key="legacy")
    page = _page_row(db, layout)
    _element_row(db, page, "main", position=0)
    unknown = _element_row(db, page, "unknown", position=0)

    response = client.get(f"/api/v1/pages/{page.id}", headers=editor_headers)
    assert response.status_code == 200
    elements = response.json()["elements"]
    assert [el["slot_key"] for el in elements] == ["main", "unknown"]
    assert elements[1]["id"] == unknown.id


# --- Update page --------------------------------------------------------------


def test_update_page_metadata_and_status_transitions(
    client: TestClient, editor_headers: dict[str, str],
    admin_headers: dict[str, str], db: Session, editor
) -> None:
    layout = _create_layout(client, admin_headers)
    media = _media_row(db)
    page = _create_page_ok(client, editor_headers, layout["id"])
    url = f"/api/v1/pages/{page['id']}"

    updated = client.patch(
        url,
        headers=editor_headers,
        json={
            "title": "  Neuer Titel  ",
            "slug": "  Neuer Slug  ",
            "meta_title": "  SEO  ",
            "meta_description": "  Beschreibung  ",
            "og_image_id": media.id,
        },
    )
    assert updated.status_code == 200, updated.text
    body = updated.json()
    assert body["title"] == "Neuer Titel"
    assert body["slug"] == "neuer-slug"
    assert body["meta_title"] == "SEO"
    assert body["meta_description"] == "Beschreibung"
    assert body["og_image_id"] == media.id
    db.expire_all()
    row = db.get(Page, page["id"])
    assert row is not None and row.updated_by_id == editor.id

    # Explicit null clears meta/og_image; same slug allowed.
    cleared = client.patch(
        url,
        headers=editor_headers,
        json={
            "slug": "Neuer Slug",
            "meta_title": None,
            "meta_description": None,
            "og_image_id": None,
        },
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["slug"] == "neuer-slug"
    assert cleared.json()["meta_title"] is None
    assert cleared.json()["meta_description"] is None
    assert cleared.json()["og_image_id"] is None

    # Null for non-nullable fields -> 422.
    for field in ("title", "slug", "layout_id", "status"):
        response = client.patch(url, headers=editor_headers, json={field: None})
        assert response.status_code == 422, field

    # Extra field -> 422.
    assert (
        client.patch(url, headers=editor_headers, json={"nope": 1}).status_code == 422
    )

    # Slug conflict -> 409; empty slug -> 422; missing og_image -> 422.
    _create_page_ok(client, editor_headers, layout["id"], slug="other")
    conflict = client.patch(url, headers=editor_headers, json={"slug": "Other"})
    assert conflict.status_code == 409
    assert conflict.json()["detail"] == "Der Slug 'other' wird bereits verwendet."
    empty = client.patch(url, headers=editor_headers, json={"slug": "???"})
    assert empty.status_code == 422
    assert empty.json()["detail"] == "Der Slug darf nicht leer sein."
    bad_media = client.patch(
        url, headers=editor_headers, json={"og_image_id": 9999}
    )
    assert bad_media.status_code == 422
    assert bad_media.json()["detail"] == "Medium mit der ID 9999 existiert nicht."

    # Status transitions.
    published = client.patch(url, headers=editor_headers, json={"status": "published"})
    assert published.status_code == 200
    published_at = published.json()["published_at"]
    assert published_at is not None
    assert published.json()["status"] == "published"

    again = client.patch(url, headers=editor_headers, json={"status": "published"})
    assert again.status_code == 200
    assert again.json()["published_at"] == published_at

    metadata_only = client.patch(
        url, headers=editor_headers, json={"title": "Nur Metadaten"}
    )
    assert metadata_only.status_code == 200
    assert metadata_only.json()["published_at"] == published_at

    draft = client.patch(url, headers=editor_headers, json={"status": "draft"})
    assert draft.status_code == 200
    assert draft.json()["status"] == "draft"
    assert draft.json()["published_at"] is None

    # Missing page -> 404.
    assert (
        client.patch(
            "/api/v1/pages/9999", headers=editor_headers, json={"title": "X"}
        ).status_code
        == 404
    )


def test_update_page_layout_switch(
    client: TestClient, editor_headers: dict[str, str],
    admin_headers: dict[str, str], db: Session
) -> None:
    old_layout = _create_layout(
        client, admin_headers, key="old", slots=[_slot("main"), _slot("aside")]
    )
    new_layout = _create_layout(
        client,
        headers=admin_headers,
        key="new",
        slots=[_slot("main"), _slot("aside")],
    )
    page = _create_page_ok(client, editor_headers, old_layout["id"])
    page_id = page["id"]
    text_el = _add_element(client, editor_headers, page_id, "main").json()
    _add_element(client, editor_headers, page_id, "aside")

    # Same layout id skips switch validation.
    same = client.patch(
        f"/api/v1/pages/{page_id}",
        headers=editor_headers,
        json={"layout_id": old_layout["id"]},
    )
    assert same.status_code == 200

    # Missing layout -> 422.
    missing = client.patch(
        f"/api/v1/pages/{page_id}",
        headers=editor_headers,
        json={"layout_id": 9999},
    )
    assert missing.status_code == 422
    assert missing.json()["detail"] == "Layout mit der ID 9999 existiert nicht."

    # Successful switch keeps elements and positions.
    switched = client.patch(
        f"/api/v1/pages/{page_id}",
        headers=editor_headers,
        json={"layout_id": new_layout["id"]},
    )
    assert switched.status_code == 200, switched.text
    body = switched.json()
    assert body["layout_id"] == new_layout["id"]
    assert [el["id"] for el in body["elements"]][0] == text_el["id"]
    assert [(el["slot_key"], el["position"]) for el in body["elements"]] == [
        ("main", 0),
        ("aside", 0),
    ]

    # Conflict: new layout only allows image in main.
    conflict_layout = _create_layout(
        client,
        headers=admin_headers,
        key="conflict",
        slots=[_slot("main", allowed_kinds=["image"])],
    )
    conflict = client.patch(
        f"/api/v1/pages/{page_id}",
        headers=editor_headers,
        json={"layout_id": conflict_layout["id"]},
    )
    assert conflict.status_code == 409
    detail = conflict.json()["detail"]
    assert "Layout kann nicht gewechselt werden" in detail
    assert f"Element {text_el['id']}" in detail
    db.expire_all()
    row = db.get(Page, page_id)
    assert row is not None and row.layout_id == new_layout["id"]


def test_update_page_publish_validation(
    client: TestClient, editor_headers: dict[str, str],
    admin_headers: dict[str, str], db: Session
) -> None:
    layout = _create_layout(
        client,
        headers=admin_headers,
        slots=[
            _slot("main"),
            _slot("limited", max_elements=1),
            _slot("image_only", allowed_kinds=["image"]),
        ],
    )
    collection = _create_collection_row(db)
    draft_entry = _create_entry_row(db, collection, status=ContentStatus.DRAFT)
    published_entry = _create_entry_row(
        db, collection, status=ContentStatus.PUBLISHED, data={"title": "Live"}
    )
    page = _create_page_ok(client, editor_headers, layout["id"])
    page_id = page["id"]

    # Collection element with draft entries is allowed on publish.
    collection_el = _add_element(
        client,
        editor_headers,
        page_id,
        kind="collection",
        data={"collection_id": collection.id},
    ).json()
    # Collection item pointing to a draft entry blocks publishing.
    draft_item = _add_element(
        client,
        editor_headers,
        page_id,
        kind="collection_item",
        data={"collection_id": collection.id, "entry_id": draft_entry.id},
    ).json()

    failed = client.patch(
        f"/api/v1/pages/{page_id}",
        headers=editor_headers,
        json={"status": "published", "title": "Darf nicht gespeichert werden"},
    )
    assert failed.status_code == 422
    detail = failed.json()["detail"]
    assert "veröffentlicht" in detail
    assert f"Element {draft_item['id']}" in detail
    assert f"Eintrag {draft_entry.id}" in detail
    db.expire_all()
    row = db.get(Page, page_id)
    assert row is not None
    assert row.status == ContentStatus.DRAFT
    assert row.published_at is None
    assert row.title == "Start"

    # Update item to a published entry -> publish succeeds.
    fixed = client.patch(
        f"/api/v1/pages/{page_id}/elements/{draft_item['id']}",
        headers=editor_headers,
        json={
            "data": {
                "collection_id": collection.id,
                "entry_id": published_entry.id,
            }
        },
    )
    assert fixed.status_code == 200, fixed.text
    published = client.patch(
        f"/api/v1/pages/{page_id}",
        headers=editor_headers,
        json={"status": "published"},
    )
    assert published.status_code == 200, published.text
    assert published.json()["published_at"] is not None
    assert collection_el["id"] in [el["id"] for el in published.json()["elements"]]

    # An already published page stays editable after a referenced entry is
    # unpublished: sending the unchanged status in a full-form PATCH does not
    # re-run publish validation (PLAN §3.6).
    published_item = client.post(
        f"/api/v1/pages/{page_id}/elements",
        headers=editor_headers,
        json={
            "slot_key": "main",
            "kind": "collection_item",
            "data": {
                "collection_id": collection.id,
                "entry_id": published_entry.id,
            },
        },
    )
    assert published_item.status_code == 201, published_item.text
    published_entry.status = ContentStatus.DRAFT
    db.commit()
    full_save = client.patch(
        f"/api/v1/pages/{page_id}",
        headers=editor_headers,
        json={"status": "published", "title": "Titel nach Unpublish"},
    )
    assert full_save.status_code == 200, full_save.text
    assert full_save.json()["title"] == "Titel nach Unpublish"
    assert full_save.json()["published_at"] == published.json()["published_at"]
    published_entry.status = ContentStatus.PUBLISHED
    db.commit()
    deleted_item = client.delete(
        f"/api/v1/pages/{page_id}/elements/{published_item.json()['id']}",
        headers=editor_headers,
    )
    assert deleted_item.status_code == 204

    # Metadata-only update on published page does not re-run publish validation.
    metadata = client.patch(
        f"/api/v1/pages/{page_id}",
        headers=editor_headers,
        json={"title": "Titel ok"},
    )
    assert metadata.status_code == 200
    assert metadata.json()["title"] == "Titel ok"

    # Unpublishing and re-publishing validates again (draft -> published).
    draft_again = client.patch(
        f"/api/v1/pages/{page_id}",
        headers=editor_headers,
        json={"status": "draft"},
    )
    assert draft_again.status_code == 200
    collection_el_row = db.get(PageElement, collection_el["id"])
    assert collection_el_row is not None
    collection_el_row.data = {"collection_id": 999999}
    db.commit()
    republish = client.patch(
        f"/api/v1/pages/{page_id}",
        headers=editor_headers,
        json={"status": "published"},
    )
    assert republish.status_code == 422
    assert "Sammlung" in republish.json()["detail"]

    # Publish validation also covers slot constraints (kind not allowed /
    # max_elements / corrupt slot).
    other_layout = _create_layout(
        client,
        headers=admin_headers,
        key="strict",
        slots=[
            _slot("main", allowed_kinds=["image"]),
            _slot("limited", max_elements=1),
        ],
    )
    db.expire_all()
    page_row = db.get(Page, page_id)
    assert page_row is not None
    page_row.layout_id = other_layout["id"]
    db.commit()
    # Stored elements now violate the new layout; publishing validates them.
    invalid = client.patch(
        f"/api/v1/pages/{page_id}",
        headers=editor_headers,
        json={"status": "published"},
    )
    assert invalid.status_code == 422
    detail = invalid.json()["detail"]
    assert "Bereich existiert im neuen Layout nicht" in detail or "nicht erlaubt" in detail


def test_update_page_publish_invalid_legacy_element(
    client: TestClient, editor_headers: dict[str, str],
    admin_headers: dict[str, str], db: Session
) -> None:
    layout = _create_layout(client, admin_headers)
    page = _create_page_ok(client, editor_headers, layout["id"])
    db.expire_all()
    page_row = db.get(Page, page["id"])
    assert page_row is not None
    element = _element_row(
        db, page_row, "main", kind=ElementKind.TEXT, data={"html": 123}
    )
    response = client.patch(
        f"/api/v1/pages/{page['id']}",
        headers=editor_headers,
        json={"status": "published"},
    )
    assert response.status_code == 422
    assert f"Element {element.id}" in response.json()["detail"]
    db.expire_all()
    row = db.get(Page, page["id"])
    assert row is not None and row.status == ContentStatus.DRAFT


def test_update_page_integrity_error_is_409(
    client: TestClient, editor_headers: dict[str, str], admin_headers: dict[str, str]
) -> None:
    layout = _create_layout(client, admin_headers)
    page = _create_page_ok(client, editor_headers, layout["id"])
    with _failing_commit_patch():
        response = client.patch(
            f"/api/v1/pages/{page['id']}",
            headers=editor_headers,
            json={"slug": "race"},
        )
    assert response.status_code == 409
    assert response.json()["detail"] == "Der Slug 'race' wird bereits verwendet."


def test_update_page_integrity_error_without_slug(
    client: TestClient, editor_headers: dict[str, str], admin_headers: dict[str, str]
) -> None:
    layout = _create_layout(client, admin_headers)
    page = _create_page_ok(client, editor_headers, layout["id"])
    with _failing_commit_patch():
        response = client.patch(
            f"/api/v1/pages/{page['id']}",
            headers=editor_headers,
            json={"title": "Nur Titel"},
        )
    assert response.status_code == 409
    assert response.json()["detail"] == "Der Slug 'start' wird bereits verwendet."


# --- Delete page --------------------------------------------------------------


def test_delete_page_cascades_elements(
    client: TestClient, editor_headers: dict[str, str],
    admin_headers: dict[str, str], db: Session
) -> None:
    layout = _create_layout(client, admin_headers)
    page = _create_page_ok(client, editor_headers, layout["id"])
    page_id = page["id"]
    _add_element(client, editor_headers, page_id)

    response = client.delete(f"/api/v1/pages/{page_id}", headers=editor_headers)
    assert response.status_code == 204
    db.expire_all()
    assert db.get(Page, page_id) is None
    assert (
        db.scalars(
            select(PageElement).where(PageElement.page_id == page_id)
        ).all()
        == []
    )

    missing = client.delete(f"/api/v1/pages/{page_id}", headers=editor_headers)
    assert missing.status_code == 404
    assert (
        missing.json()["detail"]
        == f"Seite mit der ID {page_id} wurde nicht gefunden."
    )


def test_delete_page_integrity_error_is_409(
    client: TestClient, editor_headers: dict[str, str], admin_headers: dict[str, str]
) -> None:
    layout = _create_layout(client, admin_headers)
    page = _create_page_ok(client, editor_headers, layout["id"])
    with _failing_commit_patch():
        response = client.delete(
            f"/api/v1/pages/{page['id']}", headers=editor_headers
        )
    assert response.status_code == 409
    assert response.json()["detail"] == "Die Seite konnte nicht gelöscht werden."


# --- Elements: create ---------------------------------------------------------


def test_create_elements_all_kinds(
    client: TestClient, editor_headers: dict[str, str],
    admin_headers: dict[str, str], db: Session, editor
) -> None:
    layout = _create_layout(
        client,
        headers=admin_headers,
        slots=[_slot("main"), _slot("sidebar")],
    )
    media = _media_row(db)
    component = _create_component_row(db)
    collection = _create_collection_row(db)
    published_entry = _create_entry_row(
        db, collection, status=ContentStatus.PUBLISHED, data={"title": "Live"}
    )
    draft_entry = _create_entry_row(db, collection, status=ContentStatus.DRAFT)
    page = _create_page_ok(client, editor_headers, layout["id"])
    page_id = page["id"]

    # text (sanitized)
    text = _add_element(
        client,
        editor_headers,
        page_id,
        kind="text",
        data={"html": '<p onclick="x()">Hallo<script>bad()</script></p>'},
    )
    assert text.status_code == 201, text.text
    text_body = text.json()
    assert text_body["kind"] == "text"
    assert text_body["slot_key"] == "main"
    assert text_body["position"] == 0
    assert text_body["data"] == {"html": "<p>Hallo</p>"}

    # image with link variants
    for link in ["/relativ", "#anchor", "https://example.com", "mailto:a@b.example"]:
        image = _add_element(
            client,
            editor_headers,
            page_id,
            kind="image",
            data={
                "media_id": media.id,
                "alt": "  Alt  ",
                "caption": "  ",
                "link": link,
            },
        )
        assert image.status_code == 201, image.text
        assert image.json()["data"] == {
            "media_id": media.id,
            "alt": "Alt",
            "caption": None,
            "link": link,
        }

    # component
    comp = _add_element(
        client,
        editor_headers,
        page_id,
        kind="component",
        data={
            "component_id": component.id,
            "data": {"heading": "  Hallo  ", "body": "<p>x</p>"},
        },
    )
    assert comp.status_code == 201, comp.text
    assert comp.json()["data"] == {
        "component_id": component.id,
        "data": {"heading": "Hallo", "body": "<p>x</p>"},
    }

    # collection
    coll = _add_element(
        client,
        editor_headers,
        page_id,
        kind="collection",
        data={
            "collection_id": collection.id,
            "limit": 5,
            "sort": "price:desc",
            "filter": {"title": "Kurs"},
            "display": "cards",
        },
    )
    assert coll.status_code == 201, coll.text
    assert coll.json()["data"] == {
        "collection_id": collection.id,
        "limit": 5,
        "sort": "price:desc",
        "filter": {"title": "Kurs"},
        "display": "cards",
    }

    # collection_item published and draft both allowed on write.
    for entry in (published_entry, draft_entry):
        item = _add_element(
            client,
            editor_headers,
            page_id,
            kind="collection_item",
            data={"collection_id": collection.id, "entry_id": entry.id},
        )
        assert item.status_code == 201, item.text
        assert item.json()["data"] == {
            "collection_id": collection.id,
            "entry_id": entry.id,
        }

    # Default append: positions 0..n-1 in order.
    listing = client.get(f"/api/v1/pages/{page_id}", headers=editor_headers)
    elements = listing.json()["elements"]
    assert [el["position"] for el in elements] == list(range(len(elements)))
    assert elements[0]["id"] == text_body["id"]

    # Page updated_by_id set and updated_at refreshed.
    db.expire_all()
    row = db.get(Page, page_id)
    assert row is not None and row.updated_by_id == editor.id


def test_create_element_position_insert_and_errors(
    client: TestClient, editor_headers: dict[str, str],
    admin_headers: dict[str, str], db: Session
) -> None:
    component = _create_component_row(db)
    other_component = _create_component_row(db, key="other")
    collection = _create_collection_row(db)
    media = _media_row(db)
    layout = _create_layout(
        client,
        headers=admin_headers,
        slots=[
            _slot("main"),
            _slot("only_image", allowed_kinds=["image"]),
            _slot(
                "restricted",
                allowed_kinds=["component"],
                allowed_component_ids=[component.id],
            ),
            _slot("single", max_elements=1),
        ],
    )
    page = _create_page_ok(client, editor_headers, layout["id"])
    page_id = page["id"]

    # Append two then insert at position 1.
    first = _add_element(client, editor_headers, page_id).json()
    third = _add_element(client, editor_headers, page_id).json()
    inserted = _add_element(client, editor_headers, page_id, position=1)
    assert inserted.status_code == 201, inserted.text
    assert inserted.json()["position"] == 1
    detail = client.get(f"/api/v1/pages/{page_id}", headers=editor_headers).json()
    assert [el["id"] for el in detail["elements"]] == [
        first["id"],
        inserted.json()["id"],
        third["id"],
    ]
    assert [el["position"] for el in detail["elements"]] == [0, 1, 2]

    # Insert at 0 and at end.
    at_zero = _add_element(client, editor_headers, page_id, position=0)
    assert at_zero.status_code == 201
    assert at_zero.json()["position"] == 0
    at_end = _add_element(client, editor_headers, page_id, position=4)
    assert at_end.status_code == 201
    assert at_end.json()["position"] == 4

    # Out-of-range position -> 422.
    out_of_range = _add_element(client, editor_headers, page_id, position=99)
    assert out_of_range.status_code == 422
    assert "Position muss zwischen 0 und 5 liegen." == out_of_range.json()["detail"]

    # Missing page -> 404.
    missing_page = _add_element(client, editor_headers, 9999)
    assert missing_page.status_code == 404

    # Missing slot -> 422.
    missing_slot = _add_element(client, editor_headers, page_id, slot_key="nope")
    assert missing_slot.status_code == 422
    assert (
        missing_slot.json()["detail"]
        == "Bereich 'nope' existiert im Layout nicht."
    )

    # Disallowed kind -> 422.
    disallowed = _add_element(
        client, editor_headers, page_id, slot_key="only_image", kind="text"
    )
    assert disallowed.status_code == 422
    assert "nicht erlaubt" in disallowed.json()["detail"]

    # Component not in whitelist -> 422.
    not_whitelisted = _add_element(
        client,
        editor_headers,
        page_id,
        slot_key="restricted",
        kind="component",
        data={"component_id": other_component.id, "data": {"heading": "X"}},
    )
    assert not_whitelisted.status_code == 422
    assert "nicht erlaubt" in not_whitelisted.json()["detail"]
    allowed_component = _add_element(
        client,
        editor_headers,
        page_id,
        slot_key="restricted",
        kind="component",
        data={"component_id": component.id, "data": {"heading": "X"}},
    )
    assert allowed_component.status_code == 201

    # max_elements exceeded -> 422.
    single = _add_element(
        client, editor_headers, page_id, slot_key="single", kind="image",
        data={"media_id": media.id},
    )
    assert single.status_code == 201
    too_many = _add_element(
        client, editor_headers, page_id, slot_key="single", kind="image",
        data={"media_id": media.id},
    )
    assert too_many.status_code == 422
    assert "höchstens 1 Element" in too_many.json()["detail"]

    # Invalid data per kind -> 422.
    bad_data_cases = [
        ("text", {"html": 123}),
        ("text", {"html": "<p>x</p>", "extra": 1}),
        ("image", {"media_id": "x"}),
        ("image", {"media_id": media.id, "link": "ftp://x"}),
        ("component", {"component_id": component.id, "data": {"unknown": 1}}),
        ("component", {"component_id": component.id, "data": {"heading": ""}}),
        ("collection", {"collection_id": collection.id, "limit": 0}),
        ("collection", {"collection_id": collection.id, "sort": "title:up"}),
        ("collection", {"collection_id": collection.id, "filter": {"nope": "x"}}),
        ("collection_item", {"collection_id": collection.id, "entry_id": 999}),
    ]
    for kind, data in bad_data_cases:
        response = _add_element(
            client, editor_headers, page_id, kind=kind, data=data
        )
        assert response.status_code == 422, (kind, data)
        assert isinstance(response.json()["detail"], str)

    # Non-existent media / collection / component -> 422.
    assert (
        _add_element(
            client, editor_headers, page_id, kind="image", data={"media_id": 9999}
        ).status_code
        == 422
    )
    assert (
        _add_element(
            client,
            editor_headers,
            page_id,
            kind="collection",
            data={"collection_id": 9999},
        ).status_code
        == 422
    )
    assert (
        _add_element(
            client,
            editor_headers,
            page_id,
            kind="component",
            data={"component_id": 9999, "data": {}},
        ).status_code
        == 422
    )

    # Extra field in payload -> 422.
    extra = client.post(
        f"/api/v1/pages/{page_id}/elements",
        headers=editor_headers,
        json={
            "slot_key": "main",
            "kind": "text",
            "data": {"html": "<p>x</p>"},
            "id": 1,
        },
    )
    assert extra.status_code == 422

    # Huge element/page IDs -> 422.
    assert (
        client.post(
            "/api/v1/pages/2147483648/elements",
            headers=editor_headers,
            json={"slot_key": "main", "kind": "text", "data": {"html": "<p>x</p>"}},
        ).status_code
        == 422
    )
    assert (
        client.patch(
            f"/api/v1/pages/{page_id}/elements/2147483648",
            headers=editor_headers,
            json={"position": 0},
        ).status_code
        == 422
    )


def test_create_element_on_published_page_stays_published(
    client: TestClient, editor_headers: dict[str, str], admin_headers: dict[str, str],
    db: Session
) -> None:
    from datetime import datetime, timezone

    layout = _create_layout(client, admin_headers)
    page = _create_page_ok(
        client, editor_headers, layout["id"], status="published"
    )
    db.expire_all()
    page_row = db.get(Page, page["id"])
    assert page_row is not None
    page_row.updated_at = datetime(2000, 1, 1, tzinfo=timezone.utc)
    db.commit()
    response = _add_element(client, editor_headers, page["id"])
    assert response.status_code == 201
    detail = client.get(
        f"/api/v1/pages/{page['id']}", headers=editor_headers
    ).json()
    assert detail["status"] == "published"
    assert detail["published_at"] == page["published_at"]
    db.expire_all()
    refreshed = db.get(Page, page["id"])
    assert refreshed is not None
    assert refreshed.updated_at.year > 2000


def test_create_element_integrity_error_is_409(
    client: TestClient, editor_headers: dict[str, str], admin_headers: dict[str, str]
) -> None:
    layout = _create_layout(client, admin_headers)
    page = _create_page_ok(client, editor_headers, layout["id"])
    with _failing_commit_patch():
        response = _add_element(client, editor_headers, page["id"])
    assert response.status_code == 409
    assert response.json()["detail"] == "Das Element konnte nicht gespeichert werden."


# --- Elements: update ---------------------------------------------------------


def _detail_elements(client: TestClient, headers: dict, page_id: int) -> list[dict]:
    response = client.get(f"/api/v1/pages/{page_id}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["elements"]


def test_update_element_data_and_position(
    client: TestClient, editor_headers: dict[str, str],
    admin_headers: dict[str, str], db: Session, editor
) -> None:
    layout = _create_layout(
        client, admin_headers, slots=[_slot("main"), _slot("aside")]
    )
    page = _create_page_ok(client, editor_headers, layout["id"])
    page_id = page["id"]
    first = _add_element(client, editor_headers, page_id).json()
    second = _add_element(client, editor_headers, page_id).json()
    third = _add_element(client, editor_headers, page_id).json()
    base = f"/api/v1/pages/{page_id}/elements"

    # Data-only update keeps order.
    updated = client.patch(
        f"{base}/{second['id']}",
        headers=editor_headers,
        json={"data": {"html": "<p>neu</p>"}},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["data"] == {"html": "<p>neu</p>"}
    assert updated.json()["position"] == 1
    assert [el["id"] for el in _detail_elements(client, editor_headers, page_id)] == [
        first["id"],
        second["id"],
        third["id"],
    ]

    # Position-only move within slot.
    moved = client.patch(
        f"{base}/{third['id']}", headers=editor_headers, json={"position": 0}
    )
    assert moved.status_code == 200
    assert moved.json()["position"] == 0
    assert [el["id"] for el in _detail_elements(client, editor_headers, page_id)] == [
        third["id"],
        first["id"],
        second["id"],
    ]

    # Same slot key with position reorders (slot_changed False).
    reordered = client.patch(
        f"{base}/{third['id']}",
        headers=editor_headers,
        json={"slot_key": "main", "position": 2},
    )
    assert reordered.status_code == 200
    assert [el["id"] for el in _detail_elements(client, editor_headers, page_id)] == [
        first["id"],
        second["id"],
        third["id"],
    ]

    # Out-of-range position -> 422.
    bad_pos = client.patch(
        f"{base}/{first['id']}", headers=editor_headers, json={"position": 99}
    )
    assert bad_pos.status_code == 422

    # Cross-slot move without position appends and renumbers both slots.
    aside_first = _add_element(
        client, editor_headers, page_id, slot_key="aside"
    ).json()
    cross = client.patch(
        f"{base}/{first['id']}",
        headers=editor_headers,
        json={"slot_key": "aside"},
    )
    assert cross.status_code == 200, cross.text
    assert cross.json()["slot_key"] == "aside"
    assert cross.json()["position"] == 1
    elements = _detail_elements(client, editor_headers, page_id)
    assert [(el["id"], el["slot_key"], el["position"]) for el in elements] == [
        (second["id"], "main", 0),
        (third["id"], "main", 1),
        (aside_first["id"], "aside", 0),
        (first["id"], "aside", 1),
    ]

    # Cross-slot move with position inserts and renumbers.
    with_pos = client.patch(
        f"{base}/{second['id']}",
        headers=editor_headers,
        json={"slot_key": "aside", "position": 0},
    )
    assert with_pos.status_code == 200, with_pos.text
    elements = _detail_elements(client, editor_headers, page_id)
    assert [(el["id"], el["slot_key"], el["position"]) for el in elements] == [
        (third["id"], "main", 0),
        (second["id"], "aside", 0),
        (aside_first["id"], "aside", 1),
        (first["id"], "aside", 2),
    ]

    # Data + position in one call.
    combined = client.patch(
        f"{base}/{third['id']}",
        headers=editor_headers,
        json={"data": {"html": "<p>kombi</p>"}, "position": 0},
    )
    assert combined.status_code == 200
    assert combined.json()["data"] == {"html": "<p>kombi</p>"}

    db.expire_all()
    row = db.get(Page, page_id)
    assert row is not None and row.updated_by_id == editor.id


def test_update_element_constraints_and_errors(
    client: TestClient, editor_headers: dict[str, str],
    admin_headers: dict[str, str], db: Session
) -> None:
    component = _create_component_row(db)
    other_component = _create_component_row(db, key="other")
    media = _media_row(db)
    layout = _create_layout(
        client,
        headers=admin_headers,
        slots=[
            _slot("main"),
            _slot("image_only", allowed_kinds=["image"]),
            _slot(
                "restricted",
                allowed_kinds=["component"],
                allowed_component_ids=[component.id],
            ),
            _slot("single", max_elements=1),
        ],
    )
    page = _create_page_ok(client, editor_headers, layout["id"])
    page_id = page["id"]
    base = f"/api/v1/pages/{page_id}/elements"

    text = _add_element(client, editor_headers, page_id).json()
    comp = _add_element(
        client,
        editor_headers,
        page_id,
        kind="component",
        data={"component_id": component.id, "data": {"heading": "X"}},
    ).json()
    other_comp = _add_element(
        client,
        editor_headers,
        page_id,
        kind="component",
        data={"component_id": other_component.id, "data": {"heading": "Y"}},
    ).json()
    single = _add_element(
        client,
        editor_headers,
        page_id,
        slot_key="single",
        kind="image",
        data={"media_id": media.id},
    ).json()

    # Invalid data -> 422.
    bad = client.patch(
        f"{base}/{text['id']}", headers=editor_headers, json={"data": {"html": 1}}
    )
    assert bad.status_code == 422

    # Disallowed kind in target slot -> 422.
    bad_slot = client.patch(
        f"{base}/{text['id']}",
        headers=editor_headers,
        json={"slot_key": "image_only"},
    )
    assert bad_slot.status_code == 422
    assert "nicht erlaubt" in bad_slot.json()["detail"]

    # Component not whitelisted in target slot -> 422.
    bad_comp = client.patch(
        f"{base}/{other_comp['id']}",
        headers=editor_headers,
        json={"slot_key": "restricted"},
    )
    assert bad_comp.status_code == 422
    assert "nicht erlaubt" in bad_comp.json()["detail"]

    # Whitelisted component moves fine.
    ok_comp = client.patch(
        f"{base}/{comp['id']}",
        headers=editor_headers,
        json={"slot_key": "restricted"},
    )
    assert ok_comp.status_code == 200, ok_comp.text

    # max_elements in target slot enforced excluding self.
    too_many = client.patch(
        f"{base}/{text['id']}",
        headers=editor_headers,
        json={"slot_key": "single"},
    )
    assert too_many.status_code == 422
    assert "höchstens 1 Element" in too_many.json()["detail"]

    # Same element in a max_elements slot may be updated in place (self excluded).
    in_place = client.patch(
        f"{base}/{single['id']}",
        headers=editor_headers,
        json={"data": {"media_id": media.id, "alt": "Neu"}},
    )
    assert in_place.status_code == 200, in_place.text
    assert in_place.json()["data"]["alt"] == "Neu"

    # Missing element / element of another page -> 404.
    missing = client.patch(
        f"{base}/9999", headers=editor_headers, json={"position": 0}
    )
    assert missing.status_code == 404
    assert (
        missing.json()["detail"]
        == "Element mit der ID 9999 wurde auf dieser Seite nicht gefunden."
    )
    other_page = _create_page_ok(
        client, editor_headers, layout["id"], slug="other"
    )
    wrong_page = client.patch(
        f"/api/v1/pages/{other_page['id']}/elements/{text['id']}",
        headers=editor_headers,
        json={"position": 0},
    )
    assert wrong_page.status_code == 404

    # Missing page -> 404.
    missing_page = client.patch(
        f"/api/v1/pages/9999/elements/{text['id']}",
        headers=editor_headers,
        json={"position": 0},
    )
    assert missing_page.status_code == 404

    # Explicit null for non-nullable fields -> 422.
    for field in ("slot_key", "data", "position"):
        response = client.patch(
            f"{base}/{text['id']}", headers=editor_headers, json={field: None}
        )
        assert response.status_code == 422, field

    # Extra field -> 422.
    extra = client.patch(
        f"{base}/{text['id']}", headers=editor_headers, json={"kind": "image"}
    )
    assert extra.status_code == 422


def test_update_element_legacy_corrupt_data_move(
    client: TestClient, editor_headers: dict[str, str],
    admin_headers: dict[str, str], db: Session
) -> None:
    component = _create_component_row(db)
    other_component = _create_component_row(db, key="other")
    layout = _create_layout(
        client,
        headers=admin_headers,
        slots=[_slot("main"), _slot("aside")],
    )
    page = _create_page_ok(client, editor_headers, layout["id"])
    db.expire_all()
    page_row = db.get(Page, page["id"])
    assert page_row is not None
    # Legacy/corrupt stored data (non-dict) can still be moved without data.
    corrupt = _element_row(
        db, page_row, "main", kind=ElementKind.TEXT, data="kein objekt"
    )
    # Component element with missing component_id can be moved without data.
    legacy_comp = _element_row(
        db,
        page_row,
        "main",
        kind=ElementKind.COMPONENT,
        data={"unexpected": True},
        position=1,
    )
    # Component element with an unknown field in data but integer component_id.
    other_comp = _element_row(
        db,
        page_row,
        "main",
        kind=ElementKind.COMPONENT,
        data={"component_id": other_component.id, "data": {"unknown": 1}},
        position=2,
    )
    base = f"/api/v1/pages/{page['id']}/elements"

    moved = client.patch(
        f"{base}/{corrupt.id}", headers=editor_headers, json={"slot_key": "aside"}
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["slot_key"] == "aside"
    assert moved.json()["data"] == {}

    moved_comp = client.patch(
        f"{base}/{legacy_comp.id}",
        headers=editor_headers,
        json={"slot_key": "aside"},
    )
    assert moved_comp.status_code == 200, moved_comp.text
    assert moved_comp.json()["slot_key"] == "aside"

    # A component not in the whitelist of the target slot is rejected even
    # without sending new data.
    restricted = _create_layout(
        client,
        headers=admin_headers,
        key="restricted-layout",
        slots=[
            _slot(
                "only",
                allowed_kinds=["component"],
                allowed_component_ids=[component.id],
            )
        ],
    )
    db.expire_all()
    page_row = db.get(Page, page["id"])
    assert page_row is not None
    page_row.layout_id = restricted["id"]
    db.commit()
    blocked = client.patch(
        f"{base}/{other_comp.id}", headers=editor_headers, json={"slot_key": "only"}
    )
    assert blocked.status_code == 422
    assert "nicht erlaubt" in blocked.json()["detail"]

    # Missing component_id passes the whitelist check (cannot be evaluated).
    legacy_comp_id = legacy_comp.id
    db.expire_all()
    legacy_row = db.get(PageElement, legacy_comp_id)
    assert legacy_row is not None
    legacy_row.slot_key = "main"
    legacy_row.position = 0
    db.commit()
    allowed = client.patch(
        f"{base}/{legacy_comp_id}", headers=editor_headers, json={"slot_key": "only"}
    )
    assert allowed.status_code == 200, allowed.text


def test_update_element_integrity_error_is_409(
    client: TestClient, editor_headers: dict[str, str], admin_headers: dict[str, str]
) -> None:
    layout = _create_layout(client, admin_headers)
    page = _create_page_ok(client, editor_headers, layout["id"])
    element = _add_element(client, editor_headers, page["id"]).json()
    with _failing_commit_patch():
        response = client.patch(
            f"/api/v1/pages/{page['id']}/elements/{element['id']}",
            headers=editor_headers,
            json={"position": 0},
        )
    assert response.status_code == 409
    assert response.json()["detail"] == "Das Element konnte nicht gespeichert werden."


# --- Elements: delete ---------------------------------------------------------


def test_delete_element_renumbers_and_errors(
    client: TestClient, editor_headers: dict[str, str],
    admin_headers: dict[str, str], db: Session, editor
) -> None:
    layout = _create_layout(client, admin_headers)
    page = _create_page_ok(client, editor_headers, layout["id"])
    page_id = page["id"]
    first = _add_element(client, editor_headers, page_id).json()
    second = _add_element(client, editor_headers, page_id).json()
    third = _add_element(client, editor_headers, page_id).json()
    base = f"/api/v1/pages/{page_id}/elements"

    deleted = client.delete(f"{base}/{second['id']}", headers=editor_headers)
    assert deleted.status_code == 204
    db.expire_all()
    assert db.get(PageElement, second["id"]) is None
    elements = _detail_elements(client, editor_headers, page_id)
    assert [(el["id"], el["position"]) for el in elements] == [
        (first["id"], 0),
        (third["id"], 1),
    ]
    row = db.get(Page, page_id)
    assert row is not None and row.updated_by_id == editor.id

    # 404s.
    missing_element = client.delete(f"{base}/9999", headers=editor_headers)
    assert missing_element.status_code == 404
    missing_page = client.delete(
        f"/api/v1/pages/9999/elements/{first['id']}", headers=editor_headers
    )
    assert missing_page.status_code == 404
    other_page = _create_page_ok(
        client, editor_headers, layout["id"], slug="other"
    )
    wrong_page = client.delete(
        f"/api/v1/pages/{other_page['id']}/elements/{first['id']}",
        headers=editor_headers,
    )
    assert wrong_page.status_code == 404


def test_delete_element_integrity_error_is_409(
    client: TestClient, editor_headers: dict[str, str], admin_headers: dict[str, str]
) -> None:
    layout = _create_layout(client, admin_headers)
    page = _create_page_ok(client, editor_headers, layout["id"])
    element = _add_element(client, editor_headers, page["id"]).json()
    with _failing_commit_patch():
        response = client.delete(
            f"/api/v1/pages/{page['id']}/elements/{element['id']}",
            headers=editor_headers,
        )
    assert response.status_code == 409
    assert response.json()["detail"] == "Das Element konnte nicht gelöscht werden."


# --- Elements: reorder --------------------------------------------------------


def test_reorder_elements(
    client: TestClient, editor_headers: dict[str, str],
    admin_headers: dict[str, str], db: Session, editor
) -> None:
    layout = _create_layout(
        client, admin_headers, slots=[_slot("main"), _slot("aside")]
    )
    page = _create_page_ok(client, editor_headers, layout["id"])
    page_id = page["id"]
    first = _add_element(client, editor_headers, page_id).json()
    second = _add_element(client, editor_headers, page_id).json()
    third = _add_element(client, editor_headers, page_id).json()
    aside = _add_element(client, editor_headers, page_id, slot_key="aside").json()
    url = f"/api/v1/pages/{page_id}/elements/reorder"

    reordered = client.post(
        url,
        headers=editor_headers,
        json={
            "slot_key": "main",
            "element_ids": [third["id"], first["id"], second["id"]],
        },
    )
    assert reordered.status_code == 200, reordered.text
    body = reordered.json()
    assert [el["id"] for el in body] == [third["id"], first["id"], second["id"]]
    assert [el["position"] for el in body] == [0, 1, 2]
    assert all(el["slot_key"] == "main" for el in body)
    db.expire_all()
    row = db.get(Page, page_id)
    assert row is not None and row.updated_by_id == editor.id

    # Ids mismatch -> 422 (missing, extra, duplicate, foreign element).
    for ids in [
        [third["id"], first["id"]],
        [third["id"], first["id"], second["id"], aside["id"]],
        [third["id"], first["id"], first["id"]],
        [third["id"], first["id"], 9999],
    ]:
        response = client.post(
            url, headers=editor_headers, json={"slot_key": "main", "element_ids": ids}
        )
        assert response.status_code == 422, ids

    # Unknown slot -> 422.
    unknown_slot = client.post(
        url,
        headers=editor_headers,
        json={"slot_key": "nope", "element_ids": []},
    )
    assert unknown_slot.status_code == 422
    assert (
        unknown_slot.json()["detail"]
        == "Bereich 'nope' existiert im Layout nicht."
    )

    # Missing page -> 404.
    missing_page = client.post(
        "/api/v1/pages/9999/elements/reorder",
        headers=editor_headers,
        json={"slot_key": "main", "element_ids": []},
    )
    assert missing_page.status_code == 404

    # Extra field -> 422.
    extra = client.post(
        url,
        headers=editor_headers,
        json={"slot_key": "main", "element_ids": [], "x": 1},
    )
    assert extra.status_code == 422


def test_reorder_integrity_error_is_409(
    client: TestClient, editor_headers: dict[str, str], admin_headers: dict[str, str]
) -> None:
    layout = _create_layout(client, admin_headers)
    page = _create_page_ok(client, editor_headers, layout["id"])
    element = _add_element(client, editor_headers, page["id"]).json()
    with _failing_commit_patch():
        response = client.post(
            f"/api/v1/pages/{page['id']}/elements/reorder",
            headers=editor_headers,
            json={"slot_key": "main", "element_ids": [element["id"]]},
        )
    assert response.status_code == 409
    assert response.json()["detail"] == "Die Reihenfolge konnte nicht gespeichert werden."


# --- Preview token ------------------------------------------------------------


def test_preview_token_endpoint(
    client: TestClient, editor_headers: dict[str, str], admin_headers: dict[str, str]
) -> None:
    layout = _create_layout(client, admin_headers)
    draft = _create_page_ok(client, editor_headers, layout["id"], slug="draft")
    published = _create_page_ok(
        client, editor_headers, layout["id"], slug="live", status="published"
    )

    response = client.post(
        f"/api/v1/pages/{draft['id']}/preview-token", headers=editor_headers
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert isinstance(body["token"], str) and body["token"]
    assert body["expires_at"] is not None
    assert decode_preview_token(body["token"]) == draft["id"]

    published_token = client.post(
        f"/api/v1/pages/{published['id']}/preview-token", headers=admin_headers
    )
    assert published_token.status_code == 200
    assert decode_preview_token(published_token.json()["token"]) == published["id"]

    # Missing page -> 404.
    missing = client.post("/api/v1/pages/9999/preview-token", headers=editor_headers)
    assert missing.status_code == 404
    assert (
        missing.json()["detail"]
        == "Seite mit der ID 9999 wurde nicht gefunden."
    )

    # Access token from login is rejected by decode_preview_token.
    access_token = editor_headers["Authorization"].split(" ", 1)[1]
    import jwt
    import pytest

    with pytest.raises(jwt.PyJWTError):
        decode_preview_token(access_token)

    # Preview token itself cannot be used as a bearer access token.
    preview_token, _ = create_preview_token(draft["id"])
    rejected = client.get(
        "/api/v1/pages",
        headers={"Authorization": f"Bearer {preview_token}"},
    )
    assert rejected.status_code == 401
