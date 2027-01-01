"""Layout endpoint tests: CRUD, slot validation, change rules, delete guards."""
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.enums import ContentStatus, ElementKind
from app.models import Component, Layout, Page, PageElement
from app.schemas.layout import SlotDefinition
from app.services.fields import _german_pydantic_message
from app.services.layout_rules import check_layout_slot_changes, validate_slots


def _slot(key: str = "main", label: str = "Hauptbereich", **extra) -> dict:
    data = {
        "key": key,
        "label": label,
        "allowed_kinds": ["text", "image", "component", "collection", "collection_item"],
    }
    data.update(extra)
    return data


def _create_layout(
    client: TestClient,
    headers: dict[str, str],
    key: str = "standard",
    slots: list[dict] | None = None,
    **extra,
):
    payload = {
        "key": key,
        "name": extra.pop("name", "Standard"),
        "slots": slots if slots is not None else [_slot()],
    }
    payload.update(extra)
    return client.post("/api/v1/layouts", headers=headers, json=payload)


def _create_component(
    client: TestClient, headers: dict[str, str], key: str = "hero"
) -> int:
    response = client.post(
        "/api/v1/components",
        headers=headers,
        json={"key": key, "name": key.title(), "fields": []},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _make_page(
    db: Session,
    layout: Layout,
    title: str = "Start",
    slug: str = "start",
) -> Page:
    page = Page(
        title=title,
        slug=slug,
        layout_id=layout.id,
        status=ContentStatus.DRAFT,
    )
    db.add(page)
    db.commit()
    db.refresh(page)
    return page


def _add_element(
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


def test_layouts_auth_and_roles(
    client: TestClient, admin_headers: dict[str, str], editor_headers: dict[str, str]
) -> None:
    assert client.get("/api/v1/layouts").status_code == 401
    assert _create_layout(client, {}).status_code == 401
    assert client.get("/api/v1/layouts/1").status_code == 401
    assert (
        client.patch("/api/v1/layouts/1", headers={}, json={"name": "X"}).status_code
        == 401
    )
    assert client.delete("/api/v1/layouts/1").status_code == 401

    # Editors can read, but not write.
    assert client.get("/api/v1/layouts", headers=editor_headers).status_code == 200
    assert _create_layout(client, editor_headers).status_code == 403

    created = _create_layout(client, admin_headers)
    assert created.status_code == 201, created.text
    layout_id = created.json()["id"]

    assert (
        client.get(f"/api/v1/layouts/{layout_id}", headers=editor_headers).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/v1/layouts/{layout_id}",
            headers=editor_headers,
            json={"name": "X"},
        ).status_code
        == 403
    )
    assert (
        client.delete(
            f"/api/v1/layouts/{layout_id}", headers=editor_headers
        ).status_code
        == 403
    )


def test_create_read_and_list_layouts(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    slots = [
        _slot("header", "Kopfbereich", allowed_kinds=["text"], allowed_component_ids=[]),
        _slot(
            "main",
            "Hauptbereich",
            allowed_kinds=["text", "component"],
            allowed_component_ids=None,
            max_elements=5,
        ),
        _slot("footer", "Fußbereich", allowed_kinds=["image", "text"]),
    ]
    response = _create_layout(
        client,
        admin_headers,
        key="landing",
        name="Landing",
        description="Startseite",
        slots=slots,
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["key"] == "landing"
    assert body["name"] == "Landing"
    assert body["description"] == "Startseite"
    assert body["page_count"] == 0
    assert [slot["key"] for slot in body["slots"]] == ["header", "main", "footer"]
    assert body["slots"][0]["label"] == "Kopfbereich"
    assert body["slots"][0]["allowed_kinds"] == ["text"]
    assert body["slots"][0]["allowed_component_ids"] is None
    assert body["slots"][0]["max_elements"] is None
    assert body["slots"][1]["allowed_kinds"] == ["text", "component"]
    assert body["slots"][1]["allowed_component_ids"] is None
    assert body["slots"][1]["max_elements"] == 5
    assert body["slots"][2]["allowed_component_ids"] is None
    assert body["slots"][2]["max_elements"] is None

    read = client.get(f"/api/v1/layouts/{body['id']}", headers=admin_headers)
    assert read.status_code == 200
    assert read.json() == body

    # Page count is computed per layout (list uses one grouped query).
    layout = db.get(Layout, body["id"])
    assert layout is not None
    _make_page(db, layout, title="Start", slug="start")
    _make_page(db, layout, title="Über uns", slug="ueber-uns")
    other = _create_layout(client, admin_headers, key="other").json()

    listing = client.get("/api/v1/layouts", headers=admin_headers)
    assert listing.status_code == 200
    items = listing.json()
    assert [item["id"] for item in items] == [body["id"], other["id"]]
    assert [item["page_count"] for item in items] == [2, 0]
    assert items[0]["slots"] == body["slots"]

    read_counted = client.get(
        f"/api/v1/layouts/{body['id']}", headers=admin_headers
    )
    assert read_counted.status_code == 200
    assert read_counted.json()["page_count"] == 2

    missing = client.get("/api/v1/layouts/9999", headers=admin_headers)
    assert missing.status_code == 404
    assert missing.json()["detail"] == "Layout mit der ID 9999 wurde nicht gefunden."


def test_create_layout_with_component_whitelist(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    component_id = _create_component(client, admin_headers)
    response = _create_layout(
        client,
        admin_headers,
        slots=[
            _slot(
                allowed_kinds=["component"],
                allowed_component_ids=[component_id],
            )
        ],
    )
    assert response.status_code == 201, response.text
    assert response.json()["slots"][0]["allowed_component_ids"] == [component_id]


def test_create_layout_validation_errors(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    component_id = _create_component(client, admin_headers)
    bad_payloads: list[dict] = [
        {"key": "Bad_Key", "name": "X", "slots": [_slot()]},
        {"key": "x" * 101, "name": "X", "slots": [_slot()]},
        {"key": "ok", "name": "", "slots": [_slot()]},
        {"key": "ok", "name": "X", "slots": []},
        {"key": "ok", "name": "X", "slots": [_slot(), _slot()]},
        {"key": "ok", "name": "X", "slots": [_slot("Bad-Key")]},
        {"key": "ok", "name": "X", "slots": [_slot(label="   ")]},
        {"key": "ok", "name": "X", "slots": [_slot(label="x" * 256)]},
        {"key": "ok", "name": "X", "slots": [_slot(allowed_kinds=[])]},
        {"key": "ok", "name": "X", "slots": [_slot(allowed_kinds=["text", "text"])]},
        {"key": "ok", "name": "X", "slots": [_slot(allowed_kinds=["nope"])]},
        {
            "key": "ok",
            "name": "X",
            "slots": [_slot(allowed_component_ids=[9999])],
        },
        {
            "key": "ok",
            "name": "X",
            "slots": [_slot(allowed_component_ids=[component_id, component_id])],
        },
        {
            "key": "ok",
            "name": "X",
            "slots": [_slot(allowed_component_ids=[0])],
        },
        {
            "key": "ok",
            "name": "X",
            "slots": [_slot(allowed_component_ids=[-1])],
        },
        {
            "key": "ok",
            "name": "X",
            "slots": [_slot(allowed_component_ids=[True])],
        },
        {
            "key": "ok",
            "name": "X",
            "slots": [_slot(allowed_component_ids=["3"])],
        },
        {"key": "ok", "name": "X", "slots": [_slot(max_elements=0)]},
        {"key": "ok", "name": "X", "slots": [_slot(max_elements=True)]},
        {"key": "ok", "name": "X", "slots": [_slot(max_elements="3")]},
        {"key": "ok", "name": "X", "slots": [_slot(max_elements=1.5)]},
        {"key": "ok", "name": "X", "slots": [_slot(extra_prop=1)]},
        {"key": "ok", "name": "X", "slots": "nope"},
        {"key": "ok", "name": "X", "slots": [_slot()], "extra": 1},
    ]
    for payload in bad_payloads:
        response = client.post(
            "/api/v1/layouts", headers=admin_headers, json=payload
        )
        assert response.status_code == 422, payload
        detail = response.json()["detail"]
        assert isinstance(detail, str)
        assert detail

    # German message for StrictInt type errors (max_elements bool/str/float).
    bool_response = client.post(
        "/api/v1/layouts",
        headers=admin_headers,
        json={"key": "ok", "name": "X", "slots": [_slot(max_elements=True)]},
    )
    assert "Ganzzahl" in bool_response.json()["detail"]

    # German messages for the specific slot rules.
    assert (
        "mindestens eine Element-Art"
        in client.post(
            "/api/v1/layouts",
            headers=admin_headers,
            json={"key": "ok", "name": "X", "slots": [_slot(allowed_kinds=[])]},
        ).json()["detail"]
    )
    assert (
        "Element-Art doppelt"
        in client.post(
            "/api/v1/layouts",
            headers=admin_headers,
            json={
                "key": "ok",
                "name": "X",
                "slots": [_slot(allowed_kinds=["text", "text"])],
            },
        ).json()["detail"]
    )
    assert (
        "Block-ID doppelt"
        in client.post(
            "/api/v1/layouts",
            headers=admin_headers,
            json={
                "key": "ok",
                "name": "X",
                "slots": [
                    _slot(allowed_component_ids=[component_id, component_id])
                ],
            },
        ).json()["detail"]
    )
    assert (
        "mindestens 1"
        in client.post(
            "/api/v1/layouts",
            headers=admin_headers,
            json={"key": "ok", "name": "X", "slots": [_slot(allowed_component_ids=[0])]},
        ).json()["detail"]
    )
    assert (
        "Label darf nicht leer sein"
        in client.post(
            "/api/v1/layouts",
            headers=admin_headers,
            json={"key": "ok", "name": "X", "slots": [_slot(label="   ")]},
        ).json()["detail"]
    )

    # Multiple slots with a duplicated key.
    dup = client.post(
        "/api/v1/layouts",
        headers=admin_headers,
        json={"key": "ok", "name": "X", "slots": [_slot("a"), _slot("a")]},
    )
    assert dup.status_code == 422
    assert dup.json()["detail"] == "Der Bereichs-Key 'a' wird mehrfach verwendet."

    # Non-existent component id names slot and id.
    missing_comp = client.post(
        "/api/v1/layouts",
        headers=admin_headers,
        json={
            "key": "ok",
            "name": "X",
            "slots": [_slot("main", allowed_component_ids=[9999])],
        },
    )
    assert missing_comp.status_code == 422
    assert (
        missing_comp.json()["detail"]
        == "Block mit der ID 9999 existiert nicht (Bereich 'main')."
    )


def test_create_layout_duplicate_key(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    assert _create_layout(client, admin_headers).status_code == 201
    duplicate = _create_layout(client, admin_headers)
    assert duplicate.status_code == 409
    assert (
        duplicate.json()["detail"]
        == "Es existiert bereits ein Layout mit dem Key 'standard'."
    )


def test_update_layout_metadata(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    first = _create_layout(
        client, admin_headers, key="standard", name="Standard", description="Alt"
    ).json()
    _create_layout(client, admin_headers, key="other", name="Other")

    response = client.patch(
        f"/api/v1/layouts/{first['id']}",
        headers=admin_headers,
        json={"key": "standard-new", "name": "Standard Neu", "description": "Neu"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["key"] == "standard-new"
    assert body["name"] == "Standard Neu"
    assert body["description"] == "Neu"
    assert body["slots"] == first["slots"]

    # Clearing nullable description and unchanged key are allowed.
    cleared = client.patch(
        f"/api/v1/layouts/{first['id']}",
        headers=admin_headers,
        json={"description": None, "key": "standard-new"},
    )
    assert cleared.status_code == 200
    assert cleared.json()["description"] is None

    # Duplicate key conflict.
    conflict = client.patch(
        f"/api/v1/layouts/{first['id']}",
        headers=admin_headers,
        json={"key": "other"},
    )
    assert conflict.status_code == 409
    assert (
        conflict.json()["detail"]
        == "Es existiert bereits ein Layout mit dem Key 'other'."
    )

    # Explicit null is rejected for non-nullable fields.
    for field in ("key", "name", "slots"):
        null_response = client.patch(
            f"/api/v1/layouts/{first['id']}",
            headers=admin_headers,
            json={field: None},
        )
        assert null_response.status_code == 422, field
        assert "darf nicht null sein" in null_response.json()["detail"]

    empty_slots = client.patch(
        f"/api/v1/layouts/{first['id']}",
        headers=admin_headers,
        json={"slots": []},
    )
    assert empty_slots.status_code == 422
    assert "mindestens einen Bereich" in empty_slots.json()["detail"]

    extra = client.patch(
        f"/api/v1/layouts/{first['id']}",
        headers=admin_headers,
        json={"bogus": 1},
    )
    assert extra.status_code == 422

    missing = client.patch(
        "/api/v1/layouts/9999", headers=admin_headers, json={"name": "X"}
    )
    assert missing.status_code == 404
    assert "9999" in missing.json()["detail"]


def test_validate_slots_unit(db: Session) -> None:
    # Raw dict input and SlotDefinition input normalize to plain dicts.
    result = validate_slots(
        [
            {"key": "main", "label": " Haupt ", "allowed_kinds": ["text"]},
            SlotDefinition(
                key="aside",
                label="Seite",
                allowed_kinds=[ElementKind.IMAGE, ElementKind.TEXT],
                allowed_component_ids=[],
            ),
        ],
        db,
    )
    assert result == [
        {
            "key": "main",
            "label": "Haupt",
            "allowed_kinds": ["text"],
            "allowed_component_ids": None,
            "max_elements": None,
        },
        {
            "key": "aside",
            "label": "Seite",
            "allowed_kinds": ["image", "text"],
            "allowed_component_ids": None,
            "max_elements": None,
        },
    ]

    with pytest.raises(HTTPException) as non_list:
        validate_slots("nope", db)  # type: ignore[arg-type]
    assert non_list.value.status_code == 422
    assert non_list.value.detail == "Bereiche müssen eine Liste sein."

    with pytest.raises(HTTPException) as empty:
        validate_slots([], db)
    assert empty.value.status_code == 422
    assert empty.value.detail == "Ein Layout benötigt mindestens einen Bereich."

    with pytest.raises(HTTPException) as invalid:
        validate_slots([{"key": "Bad", "label": "X", "allowed_kinds": ["text"]}], db)
    assert invalid.value.status_code == 422
    detail = invalid.value.detail
    assert isinstance(detail, str)
    assert detail.startswith("Bereich (key):")

    with pytest.raises(HTTPException) as wrong_type:
        validate_slots([123], db)  # type: ignore[list-item]
    assert wrong_type.value.status_code == 422
    assert wrong_type.value.detail == "Ungültige Bereichsdefinition."


def test_german_pydantic_message_int_type() -> None:
    assert _german_pydantic_message({"type": "int_type"}) == "muss eine Ganzzahl sein."
    assert (
        _german_pydantic_message(
            {"type": "too_long", "ctx": {"max_length": 50}}
        )
        == "darf höchstens 50 Einträge enthalten."
    )
    assert (
        _german_pydantic_message(
            {"type": "too_short", "ctx": {"min_length": 1}}
        )
        == "muss mindestens 1 Eintrag enthalten."
    )


def _layout_with_slots(
    client: TestClient,
    admin_headers: dict[str, str],
    slots: list[dict],
    key: str = "standard",
) -> dict:
    response = _create_layout(client, admin_headers, key=key, slots=slots)
    assert response.status_code == 201, response.text
    return response.json()


def test_slot_removal_rules(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    layout_data = _layout_with_slots(
        client,
        admin_headers,
        [_slot("main"), _slot("aside", "Seite")],
    )
    layout = db.get(Layout, layout_data["id"])
    assert layout is not None
    page = _make_page(db, layout, title="Start", slug="start")

    # Removing an unused slot is allowed.
    unused = client.patch(
        f"/api/v1/layouts/{layout.id}",
        headers=admin_headers,
        json={"slots": [_slot("main")]},
    )
    assert unused.status_code == 200, unused.text
    assert [slot["key"] for slot in unused.json()["slots"]] == ["main"]

    # Restore aside and add an element there; removal is blocked.
    layout = db.get(Layout, layout_data["id"])
    assert layout is not None
    layout.slots = [_slot("main"), _slot("aside", "Seite")]
    db.commit()
    element = _add_element(db, page, slot_key="aside", kind=ElementKind.TEXT)
    blocked = client.patch(
        f"/api/v1/layouts/{layout.id}",
        headers=admin_headers,
        json={"slots": [_slot("main")]},
    )
    assert blocked.status_code == 409
    detail = blocked.json()["detail"]
    assert detail == (
        "Der Bereich 'aside' kann nicht entfernt werden, da noch Seitenelemente "
        f"existieren: Seite 'Start' (Element {element.id})"
    )


def test_slot_change_multiple_conflicts_aggregated(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    layout_data = _layout_with_slots(
        client,
        admin_headers,
        [_slot("main"), _slot("aside", "Seite")],
    )
    layout = db.get(Layout, layout_data["id"])
    assert layout is not None
    page = _make_page(db, layout, title="Start", slug="start")
    first = _add_element(db, page, slot_key="main", position=0)
    second = _add_element(db, page, slot_key="main", position=1)
    aside_element = _add_element(db, page, slot_key="aside", kind=ElementKind.TEXT)

    response = client.patch(
        f"/api/v1/layouts/{layout.id}",
        headers=admin_headers,
        json={
            "slots": [
                _slot("main", max_elements=1),
            ]
        },
    )
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert "Der Bereich 'aside' kann nicht entfernt werden" in detail
    assert f"Element {aside_element.id}" in detail
    assert (
        f"Die maximale Anzahl an Elementen des Bereichs 'main' darf nicht auf "
        f"1 Element verringert werden: Seite 'Start' (2 Elemente: Element "
        f"{first.id}, Element {second.id})" in detail
    )
    assert f"Element {first.id}" in detail
    assert f"Element {second.id}" in detail
    assert "; " in detail
    assert detail.index("aside") < detail.index("maximale Anzahl")

    # The layout was not mutated by the rejected update.
    db.expire_all()
    refreshed = db.get(Layout, layout.id)
    assert refreshed is not None
    assert len(refreshed.slots) == 2
    assert refreshed.slots[0]["max_elements"] is None


def test_slot_narrowing_allowed_kinds(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    layout_data = _layout_with_slots(client, admin_headers, [_slot("main")])
    layout = db.get(Layout, layout_data["id"])
    assert layout is not None
    page = _make_page(db, layout, title="Start", slug="start")
    element = _add_element(db, page, slot_key="main", kind=ElementKind.TEXT)

    # Removing an unused kind is allowed, adding a kind is allowed.
    allowed = client.patch(
        f"/api/v1/layouts/{layout.id}",
        headers=admin_headers,
        json={
            "slots": [
                _slot("main", allowed_kinds=["text", "image"])
            ]
        },
    )
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["slots"][0]["allowed_kinds"] == ["text", "image"]

    # Removing a kind used by an element is blocked.
    blocked = client.patch(
        f"/api/v1/layouts/{layout.id}",
        headers=admin_headers,
        json={"slots": [_slot("main", allowed_kinds=["image"])]},
    )
    assert blocked.status_code == 409
    assert blocked.json()["detail"] == (
        "Die erlaubten Element-Arten des Bereichs 'main' können nicht "
        f"eingeschränkt werden: Seite 'Start' (Element {element.id}, Art 'text')"
    )


def test_slot_component_whitelist_rules(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    component_id = _create_component(client, admin_headers, key="hero")
    other_id = _create_component(client, admin_headers, key="other")
    layout_data = _layout_with_slots(client, admin_headers, [_slot("main")])
    layout = db.get(Layout, layout_data["id"])
    assert layout is not None
    page = _make_page(db, layout, title="Start", slug="start")
    component_element = _add_element(
        db,
        page,
        slot_key="main",
        kind=ElementKind.COMPONENT,
        data={"component_id": component_id, "data": {}},
        position=0,
    )
    text_element = _add_element(
        db, page, slot_key="main", kind=ElementKind.TEXT, position=1
    )

    # Whitelist including the used component is allowed (non-component
    # elements do not block the whitelist).
    included = client.patch(
        f"/api/v1/layouts/{layout.id}",
        headers=admin_headers,
        json={
            "slots": [
                _slot("main", allowed_component_ids=[component_id, other_id])
            ]
        },
    )
    assert included.status_code == 200, included.text
    assert included.json()["slots"][0]["allowed_component_ids"] == [
        component_id,
        other_id,
    ]

    # Whitelist excluding the used component is blocked.
    excluded = client.patch(
        f"/api/v1/layouts/{layout.id}",
        headers=admin_headers,
        json={"slots": [_slot("main", allowed_component_ids=[other_id])]},
    )
    assert excluded.status_code == 409
    assert excluded.json()["detail"] == (
        "Die erlaubten Blöcke des Bereichs 'main' können nicht eingeschränkt "
        f"werden: Seite 'Start' (Element {component_element.id}, "
        f"Block-ID {component_id})"
    )
    assert text_element.id != component_element.id

    # Narrowing the existing whitelist is allowed as long as the used
    # component stays allowed.
    narrowed = client.patch(
        f"/api/v1/layouts/{layout.id}",
        headers=admin_headers,
        json={"slots": [_slot("main", allowed_component_ids=[component_id])]},
    )
    assert narrowed.status_code == 200, narrowed.text
    assert narrowed.json()["slots"][0]["allowed_component_ids"] == [component_id]

    # Re-include the other component before testing exclusion again.
    reincluded = client.patch(
        f"/api/v1/layouts/{layout.id}",
        headers=admin_headers,
        json={
            "slots": [
                _slot("main", allowed_component_ids=[component_id, other_id])
            ]
        },
    )
    assert reincluded.status_code == 200, reincluded.text

    # Widening to null (all components) is allowed.
    widened = client.patch(
        f"/api/v1/layouts/{layout.id}",
        headers=admin_headers,
        json={"slots": [_slot("main", allowed_component_ids=None)]},
    )
    assert widened.status_code == 200, widened.text
    assert widened.json()["slots"][0]["allowed_component_ids"] is None

    # Empty list is normalized to None and allowed.
    empty_list = client.patch(
        f"/api/v1/layouts/{layout.id}",
        headers=admin_headers,
        json={"slots": [_slot("main", allowed_component_ids=[])]},
    )
    assert empty_list.status_code == 200, empty_list.text
    assert empty_list.json()["slots"][0]["allowed_component_ids"] is None

    # A component element without a component_id is reported as "unbekannt".
    db.expire_all()
    element = db.get(PageElement, component_element.id)
    assert element is not None
    element.data = {}
    db.commit()
    unknown = client.patch(
        f"/api/v1/layouts/{layout.id}",
        headers=admin_headers,
        json={"slots": [_slot("main", allowed_component_ids=[other_id])]},
    )
    assert unknown.status_code == 409
    assert "Block-ID unbekannt" in unknown.json()["detail"]


def test_slot_max_elements_rules(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    layout_data = _layout_with_slots(client, admin_headers, [_slot("main")])
    layout = db.get(Layout, layout_data["id"])
    assert layout is not None
    page = _make_page(db, layout, title="Start", slug="start")
    _add_element(db, page, slot_key="main", position=0)
    _add_element(db, page, slot_key="main", position=1)

    # Equal to the current count is allowed.
    equal = client.patch(
        f"/api/v1/layouts/{layout.id}",
        headers=admin_headers,
        json={"slots": [_slot("main", max_elements=2)]},
    )
    assert equal.status_code == 200, equal.text
    assert equal.json()["slots"][0]["max_elements"] == 2

    # Below the current count is blocked.
    below = client.patch(
        f"/api/v1/layouts/{layout.id}",
        headers=admin_headers,
        json={"slots": [_slot("main", max_elements=1)]},
    )
    assert below.status_code == 409
    assert "2 Elemente: Element" in below.json()["detail"]
    assert "auf 1 Element verringert" in below.json()["detail"]

    # Raising and removing the limit are allowed.
    raised = client.patch(
        f"/api/v1/layouts/{layout.id}",
        headers=admin_headers,
        json={"slots": [_slot("main", max_elements=5)]},
    )
    assert raised.status_code == 200
    removed = client.patch(
        f"/api/v1/layouts/{layout.id}",
        headers=admin_headers,
        json={"slots": [_slot("main", max_elements=None)]},
    )
    assert removed.status_code == 200
    assert removed.json()["slots"][0]["max_elements"] is None


def test_slot_rename_and_reorder(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    layout_data = _layout_with_slots(
        client, admin_headers, [_slot("main"), _slot("aside", "Seite")]
    )
    layout = db.get(Layout, layout_data["id"])
    assert layout is not None

    # Reordering slots is allowed.
    reordered = client.patch(
        f"/api/v1/layouts/{layout.id}",
        headers=admin_headers,
        json={"slots": [_slot("aside", "Seite"), _slot("main")]},
    )
    assert reordered.status_code == 200, reordered.text
    assert [slot["key"] for slot in reordered.json()["slots"]] == ["aside", "main"]

    # Renaming an unused slot (new key appears, old key removed) is allowed.
    renamed = client.patch(
        f"/api/v1/layouts/{layout.id}",
        headers=admin_headers,
        json={"slots": [_slot("sidebar", "Seite"), _slot("main")]},
    )
    assert renamed.status_code == 200, renamed.text
    assert [slot["key"] for slot in renamed.json()["slots"]] == ["sidebar", "main"]

    # Renaming a slot that still has elements is blocked as a removal.
    page = _make_page(db, layout, title="Start", slug="start")
    element = _add_element(db, page, slot_key="main", kind=ElementKind.TEXT)
    blocked = client.patch(
        f"/api/v1/layouts/{layout.id}",
        headers=admin_headers,
        json={"slots": [_slot("sidebar", "Seite"), _slot("content")]},
    )
    assert blocked.status_code == 409
    assert "Der Bereich 'main' kann nicht entfernt werden" in blocked.json()["detail"]
    assert f"Element {element.id}" in blocked.json()["detail"]


def test_slot_changes_ignore_other_layouts_and_untouched_slots(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    target_data = _layout_with_slots(
        client, admin_headers, [_slot("main"), _slot("aside", "Seite")], key="target"
    )
    other_data = _layout_with_slots(
        client, admin_headers, [_slot("main")], key="other"
    )
    target = db.get(Layout, target_data["id"])
    other = db.get(Layout, other_data["id"])
    assert target is not None and other is not None

    # Elements on pages of the OTHER layout do not block changes on target.
    other_page = _make_page(db, other, title="Andere", slug="andere")
    _add_element(db, other_page, slot_key="main", kind=ElementKind.TEXT)
    _add_element(db, other_page, slot_key="main", kind=ElementKind.TEXT, position=1)

    # Elements in untouched slots do not block unrelated widening.
    target_page = _make_page(db, target, title="Start", slug="start")
    _add_element(
        db,
        target_page,
        slot_key="aside",
        kind=ElementKind.COMPONENT,
        data={"component_id": 123, "data": {}},
    )

    response = client.patch(
        f"/api/v1/layouts/{target.id}",
        headers=admin_headers,
        json={
            "slots": [
                _slot("main", allowed_kinds=["text"], max_elements=1),
                _slot("aside", "Seite"),
            ]
        },
    )
    assert response.status_code == 200, response.text


def test_patch_layout_with_legacy_slots_missing_fields(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    # Layout created directly in the DB with minimal slot definitions.
    layout = Layout(key="legacy", name="Legacy", slots=[{"key": "main", "label": "Main"}])
    db.add(layout)
    db.commit()
    db.refresh(layout)

    response = client.patch(
        f"/api/v1/layouts/{layout.id}",
        headers=admin_headers,
        json={"slots": [_slot("main", allowed_kinds=["text"])]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["slots"][0]["allowed_kinds"] == ["text"]

    # A layout with empty slots list can be updated freely.
    empty_layout = Layout(key="empty", name="Empty", slots=[])
    db.add(empty_layout)
    db.commit()
    db.refresh(empty_layout)
    updated = client.patch(
        f"/api/v1/layouts/{empty_layout.id}",
        headers=admin_headers,
        json={"slots": [_slot("main")]},
    )
    assert updated.status_code == 200, updated.text


def test_check_layout_slot_changes_unit(
    db: Session, admin_headers: dict[str, str], client: TestClient
) -> None:
    layout = Layout(key="unit", name="Unit", slots=[{"key": "main", "label": "Main"}])
    db.add(layout)
    db.commit()
    db.refresh(layout)

    new_slots = validate_slots([_slot("main")], db)
    assert check_layout_slot_changes(db, layout, new_slots) is None


def test_delete_layout_unused_and_used(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    unused = _create_layout(client, admin_headers, key="unused").json()
    response = client.delete(
        f"/api/v1/layouts/{unused['id']}", headers=admin_headers
    )
    assert response.status_code == 204
    assert db.get(Layout, unused["id"]) is None
    missing = client.delete(
        f"/api/v1/layouts/{unused['id']}", headers=admin_headers
    )
    assert missing.status_code == 404
    assert "wurde nicht gefunden" in missing.json()["detail"]

    used_data = _create_layout(client, admin_headers, key="used").json()
    layout = db.get(Layout, used_data["id"])
    assert layout is not None
    page = _make_page(db, layout, title="Start", slug="start")
    blocked = client.delete(
        f"/api/v1/layouts/{layout.id}", headers=admin_headers
    )
    assert blocked.status_code == 409
    detail = blocked.json()["detail"]
    assert detail == (
        "Das Layout kann nicht gelöscht werden, da noch Referenzen existieren: "
        f"Seite 'Start' (ID {page.id})."
    )

    # After the page is removed, deletion succeeds.
    db.delete(page)
    db.commit()
    deleted = client.delete(
        f"/api/v1/layouts/{layout.id}", headers=admin_headers
    )
    assert deleted.status_code == 204


def test_layout_integrity_errors_are_mapped_to_409(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    from tests import conftest

    original_factory = conftest.TestingSessionLocal

    class CommitFailingSession:
        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, name):
            return getattr(self._inner, name)

        def commit(self):
            from sqlalchemy.exc import IntegrityError

            raise IntegrityError("stmt", {}, Exception("duplicate"))

        def rollback(self):
            return self._inner.rollback()

        def close(self):
            return self._inner.close()

    with patch.object(
        conftest,
        "TestingSessionLocal",
        side_effect=lambda: CommitFailingSession(original_factory()),
    ):
        response = client.post(
            "/api/v1/layouts",
            headers=admin_headers,
            json={"key": "race", "name": "Race", "slots": [_slot()]},
        )
    assert response.status_code == 409
    assert response.json()["detail"] == (
        "Es existiert bereits ein Layout mit dem Key 'race'."
    )

    created = _create_layout(client, admin_headers, key="existing").json()
    with patch.object(
        conftest,
        "TestingSessionLocal",
        side_effect=lambda: CommitFailingSession(original_factory()),
    ):
        response = client.patch(
            f"/api/v1/layouts/{created['id']}",
            headers=admin_headers,
            json={"name": "Neu"},
        )
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail == (
        "Das Layout konnte nicht gespeichert werden. Bitte prüfe Key und Referenzen."
    )


def test_component_whitelist_reference_check_uses_existing_components(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    component = Component(key="hero", name="Hero", fields=[])
    db.add(component)
    db.commit()
    db.refresh(component)
    response = _create_layout(
        client,
        admin_headers,
        slots=[
            _slot(
                "main",
                allowed_component_ids=[component.id],
            ),
            _slot("aside", "Seite", allowed_component_ids=[component.id]),
        ],
    )
    assert response.status_code == 201, response.text


# --- Review follow-up fixes ----------------------------------------------------
def _commit_failing_session():
    from tests import conftest

    original_factory = conftest.TestingSessionLocal

    class CommitFailingSession:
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

    return patch.object(
        conftest,
        "TestingSessionLocal",
        side_effect=lambda: CommitFailingSession(original_factory()),
    )


def test_layout_delete_integrity_error_is_409(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    created = _create_layout(client, admin_headers, key="racy").json()
    calls = {"rollback": 0}

    class SpySession:
        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, name):
            return getattr(self._inner, name)

        def commit(self):
            from sqlalchemy.exc import IntegrityError

            raise IntegrityError("stmt", {}, Exception("race"))

        def rollback(self):
            calls["rollback"] += 1
            return self._inner.rollback()

        def close(self):
            return self._inner.close()

    from tests import conftest

    original_factory = conftest.TestingSessionLocal
    with patch.object(
        conftest,
        "TestingSessionLocal",
        side_effect=lambda: SpySession(original_factory()),
    ):
        response = client.delete(
            f"/api/v1/layouts/{created['id']}", headers=admin_headers
        )
    assert response.status_code == 409
    assert "Seiten" in response.json()["detail"]
    assert calls["rollback"] == 1
    db.expire_all()
    assert db.get(Layout, created["id"]) is not None


def test_layout_ids_are_bounded(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    too_large = 2_147_483_648
    assert (
        client.get(f"/api/v1/layouts/{too_large}", headers=admin_headers).status_code
        == 422
    )
    assert (
        client.patch(
            f"/api/v1/layouts/{too_large}",
            headers=admin_headers,
            json={"name": "X"},
        ).status_code
        == 422
    )
    assert (
        client.delete(
            f"/api/v1/layouts/{too_large}", headers=admin_headers
        ).status_code
        == 422
    )
    assert (
        client.get("/api/v1/layouts/0", headers=admin_headers).status_code == 422
    )
    huge_whitelist = client.post(
        "/api/v1/layouts",
        headers=admin_headers,
        json={
            "key": "huge",
            "name": "Huge",
            "slots": [_slot(allowed_component_ids=[too_large])],
        },
    )
    assert huge_whitelist.status_code == 422
    assert (
        huge_whitelist.json()["detail"]
        == "slots.0.allowed_component_ids.0: darf höchstens 2147483647 sein."
    )


def test_layout_limits_and_blank_names(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    blank_create = client.post(
        "/api/v1/layouts",
        headers=admin_headers,
        json={"key": "blank", "name": "   ", "slots": [_slot()]},
    )
    assert blank_create.status_code == 422
    assert "Name darf nicht leer sein" in blank_create.json()["detail"]

    created = _create_layout(client, admin_headers, key="trim", name="  Trim  ").json()
    assert created["name"] == "Trim"
    blank_update = client.patch(
        f"/api/v1/layouts/{created['id']}",
        headers=admin_headers,
        json={"name": "   "},
    )
    assert blank_update.status_code == 422

    too_many_slots = client.post(
        "/api/v1/layouts",
        headers=admin_headers,
        json={
            "key": "many",
            "name": "Many",
            "slots": [_slot(f"slot_{i}") for i in range(51)],
        },
    )
    assert too_many_slots.status_code == 422
    assert (
        too_many_slots.json()["detail"]
        == "slots: darf höchstens 50 Einträge enthalten."
    )

    too_many_ids = client.post(
        "/api/v1/layouts",
        headers=admin_headers,
        json={
            "key": "ids",
            "name": "Ids",
            "slots": [_slot(allowed_component_ids=list(range(1, 202)))],
        },
    )
    assert too_many_ids.status_code == 422
    assert (
        too_many_ids.json()["detail"]
        == "slots.0.allowed_component_ids: darf höchstens 200 Einträge enthalten."
    )

    too_many_elements = client.post(
        "/api/v1/layouts",
        headers=admin_headers,
        json={
            "key": "max",
            "name": "Max",
            "slots": [_slot(max_elements=1001)],
        },
    )
    assert too_many_elements.status_code == 422
    assert (
        too_many_elements.json()["detail"]
        == "slots.0.max_elements: darf höchstens 1000 sein."
    )


def test_layout_get_returns_legacy_slots(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    legacy = Layout(
        key="legacy",
        name="Legacy",
        slots=[
            {"key": "main", "label": "Main"},
            {
                "key": "aside",
                "label": "Seite",
                "allowed_kinds": ["text"],
                "allowed_component_ids": [],
            },
        ],
    )
    db.add(legacy)
    db.commit()
    db.refresh(legacy)

    read = client.get(f"/api/v1/layouts/{legacy.id}", headers=admin_headers)
    assert read.status_code == 200, read.text
    slots = read.json()["slots"]
    assert slots[0]["key"] == "main"
    assert slots[0]["allowed_kinds"] == [
        "text",
        "image",
        "component",
        "collection",
        "collection_item",
    ]
    assert slots[0]["allowed_component_ids"] is None
    assert slots[1]["allowed_component_ids"] is None

    listing = client.get("/api/v1/layouts", headers=admin_headers)
    assert listing.status_code == 200
    assert listing.json()[0]["slots"] == slots

    # Corrupt slots (non-dict entries, unknown kinds, bad ids/limits) are
    # normalized or dropped in responses instead of raising 500.
    corrupt = Layout(
        key="corrupt",
        name="Corrupt",
        slots=[
            "kaputt",
            {"key": ["main"], "label": 3},
            {
                "key": "main",
                "label": "Main",
                "allowed_kinds": ["text", "nope", "text"],
                "allowed_component_ids": ["1", True, 5, -1, 2_147_483_648],
                "max_elements": 0,
            },
            {
                "key": "aside",
                "label": "Seite",
                "allowed_kinds": ["nope"],
                "allowed_component_ids": [],
                "max_elements": "3",
            },
        ],
    )
    db.add(corrupt)
    db.commit()
    db.refresh(corrupt)
    corrupt_read = client.get(
        f"/api/v1/layouts/{corrupt.id}", headers=admin_headers
    )
    assert corrupt_read.status_code == 200, corrupt_read.text
    corrupt_slots = corrupt_read.json()["slots"]
    assert len(corrupt_slots) == 3
    assert corrupt_slots[0] == {
        "key": "",
        "label": "",
        "allowed_kinds": [
            "text",
            "image",
            "component",
            "collection",
            "collection_item",
        ],
        "allowed_component_ids": None,
        "max_elements": None,
    }
    assert corrupt_slots[1]["allowed_kinds"] == ["text"]
    assert corrupt_slots[1]["allowed_component_ids"] == [5]
    assert corrupt_slots[1]["max_elements"] is None
    assert corrupt_slots[2]["allowed_kinds"] == [
        "text",
        "image",
        "component",
        "collection",
        "collection_item",
    ]
    assert corrupt_slots[2]["max_elements"] is None

    # PATCH on a layout with an unhashable legacy slot key does not crash.
    patched = client.patch(
        f"/api/v1/layouts/{corrupt.id}",
        headers=admin_headers,
        json={"slots": [_slot("main")]},
    )
    assert patched.status_code == 200, patched.text


def test_slot_same_slot_multiple_conflicts_aggregated(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    component_id = _create_component(client, admin_headers, key="hero")
    other_id = _create_component(client, admin_headers, key="other")
    layout_data = _layout_with_slots(client, admin_headers, [_slot("main")])
    layout = db.get(Layout, layout_data["id"])
    assert layout is not None
    page = _make_page(db, layout, title="Start", slug="start")
    component_element = _add_element(
        db,
        page,
        slot_key="main",
        kind=ElementKind.COMPONENT,
        data={"component_id": component_id, "data": {}},
        position=0,
    )
    _add_element(db, page, slot_key="main", kind=ElementKind.TEXT, position=1)

    response = client.patch(
        f"/api/v1/layouts/{layout.id}",
        headers=admin_headers,
        json={
            "slots": [
                _slot(
                    "main",
                    allowed_kinds=["component"],
                    allowed_component_ids=[other_id],
                    max_elements=1,
                )
            ]
        },
    )
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert "Die erlaubten Element-Arten des Bereichs 'main'" in detail
    assert "Art 'text'" in detail
    assert "Die erlaubten Blöcke des Bereichs 'main'" in detail
    assert f"Block-ID {component_id}" in detail
    assert "Die maximale Anzahl an Elementen des Bereichs 'main'" in detail
    assert detail.count("; ") == 2
    assert f"Element {component_element.id}" in detail


def test_slot_changes_tolerate_malformed_element_data(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    allowed_id = _create_component(client, admin_headers, key="allowed")
    layout_data = _layout_with_slots(client, admin_headers, [_slot("main")])
    layout = db.get(Layout, layout_data["id"])
    assert layout is not None
    page = _make_page(db, layout, title="Start", slug="start")
    _add_element(
        db,
        page,
        slot_key="main",
        kind=ElementKind.COMPONENT,
        data={"component_id": "kaputt", "data": {}},
    )
    _add_element(db, page, slot_key="main", kind=ElementKind.COMPONENT, data={})
    response = client.patch(
        f"/api/v1/layouts/{layout.id}",
        headers=admin_headers,
        json={"slots": [_slot("main", allowed_component_ids=[allowed_id])]},
    )
    assert response.status_code == 409
    assert response.json()["detail"].count("Block-ID unbekannt") == 2


def test_check_layout_slot_changes_ignores_non_dict_legacy_slots(
    db: Session,
) -> None:
    layout = Layout(
        key="unit2",
        name="Unit2",
        slots=[{"key": "main", "label": "Main"}, "kaputt"],
    )
    db.add(layout)
    db.commit()
    db.refresh(layout)
    new_slots = validate_slots([_slot("main")], db)
    assert check_layout_slot_changes(db, layout, new_slots) is None


def test_max_elements_is_checked_per_page(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    layout_data = _layout_with_slots(client, admin_headers, [_slot("main")])
    layout = db.get(Layout, layout_data["id"])
    assert layout is not None
    first_page = _make_page(db, layout, title="Start", slug="start")
    second_page = _make_page(db, layout, title="Über uns", slug="ueber-uns")
    first = _add_element(db, first_page, slot_key="main", position=0)
    second = _add_element(db, second_page, slot_key="main", position=0)

    # Two pages with one element each: a limit of 1 is valid.
    allowed = client.patch(
        f"/api/v1/layouts/{layout.id}",
        headers=admin_headers,
        json={"slots": [_slot("main", max_elements=1)]},
    )
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["slots"][0]["max_elements"] == 1

    # A second element on one page violates the limit for that page only.
    third = _add_element(db, first_page, slot_key="main", position=1)
    blocked = client.patch(
        f"/api/v1/layouts/{layout.id}",
        headers=admin_headers,
        json={"slots": [_slot("main", max_elements=1)]},
    )
    assert blocked.status_code == 409
    detail = blocked.json()["detail"]
    assert f"Seite 'Start' (2 Elemente: Element {first.id}, Element {third.id})" in detail
    assert "Über uns" not in detail
    assert second.id != first.id


def test_layout_list_pagination_and_corrupt_slots_container(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    for key in ("a", "b", "c"):
        assert _create_layout(client, admin_headers, key=key).status_code == 201
    page = client.get("/api/v1/layouts?limit=1&offset=1", headers=admin_headers)
    assert page.status_code == 200
    assert [item["key"] for item in page.json()] == ["b"]

    corrupt = Layout(key="corrupt-top", name="Corrupt", slots=123)
    db.add(corrupt)
    db.commit()
    db.refresh(corrupt)
    read = client.get(f"/api/v1/layouts/{corrupt.id}", headers=admin_headers)
    assert read.status_code == 200
    assert read.json()["slots"] == []
    patched = client.patch(
        f"/api/v1/layouts/{corrupt.id}",
        headers=admin_headers,
        json={"slots": [_slot("main")]},
    )
    assert patched.status_code == 200
    assert patched.json()["slots"][0]["key"] == "main"
