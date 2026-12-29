"""Component ("Blöcke") endpoint tests: CRUD, field validation, schema evolution, delete guards."""
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.enums import ContentStatus, ElementKind
from app.models import Component, Layout, Page, PageElement


def _field(key: str, ftype: str, **extra) -> dict:
    data = {"key": key, "label": key.title(), "type": ftype}
    data.update(extra)
    return data


def _create_component(
    client: TestClient,
    headers: dict[str, str],
    key: str = "hero",
    fields: list[dict] | None = None,
    **extra,
):
    payload = {
        "key": key,
        "name": extra.pop("name", "Hero"),
        "fields": fields if fields is not None else [_field("heading", "text")],
    }
    payload.update(extra)
    return client.post("/api/v1/components", headers=headers, json=payload)


def _create_page_with_elements(
    db: Session,
    elements: list[tuple[ElementKind, dict]],
    *,
    layout_key: str = "standard",
    layout_name: str = "Standard",
    page_title: str = "Start",
    page_slug: str = "start",
) -> tuple[Layout, Page, list[PageElement]]:
    layout = Layout(key=layout_key, name=layout_name, slots=[])
    db.add(layout)
    db.commit()
    db.refresh(layout)
    page = Page(
        title=page_title,
        slug=page_slug,
        layout_id=layout.id,
        status=ContentStatus.DRAFT,
    )
    db.add(page)
    db.commit()
    db.refresh(page)
    created: list[PageElement] = []
    for position, (kind, data) in enumerate(elements):
        element = PageElement(
            page_id=page.id,
            slot_key="main",
            position=position,
            kind=kind,
            data=data,
        )
        db.add(element)
        db.commit()
        db.refresh(element)
        created.append(element)
    return layout, page, created


def test_components_auth_and_roles(
    client: TestClient, admin_headers: dict[str, str], editor_headers: dict[str, str]
) -> None:
    assert client.get("/api/v1/components").status_code == 401
    assert _create_component(client, {}).status_code == 401
    assert client.get("/api/v1/components/1").status_code == 401
    assert (
        client.patch(
            "/api/v1/components/1", headers={}, json={"name": "X"}
        ).status_code
        == 401
    )
    assert client.delete("/api/v1/components/1").status_code == 401

    # Editors can read, but not write.
    assert client.get("/api/v1/components", headers=editor_headers).status_code == 200
    assert _create_component(client, editor_headers).status_code == 403

    created = _create_component(client, admin_headers)
    assert created.status_code == 201
    component_id = created.json()["id"]

    assert (
        client.get(
            f"/api/v1/components/{component_id}", headers=editor_headers
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/v1/components/{component_id}",
            headers=editor_headers,
            json={"name": "X"},
        ).status_code
        == 403
    )
    assert (
        client.delete(
            f"/api/v1/components/{component_id}", headers=editor_headers
        ).status_code
        == 403
    )


def test_create_read_and_list_components(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    fields = [
        _field("heading", "text", required=True, options={"max_length": 120}),
        _field("body", "richtext", help_text="Beschreibung"),
    ]
    response = _create_component(
        client,
        admin_headers,
        key="hero",
        name="Hero",
        description="Großer Auftritt",
        icon="  star  ",
        fields=fields,
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["key"] == "hero"
    assert body["name"] == "Hero"
    assert body["description"] == "Großer Auftritt"
    assert body["icon"] == "star"
    assert body["usage_count"] == 0
    assert body["fields"][0]["options"] == {"max_length": 120}
    assert body["fields"][1]["help_text"] == "Beschreibung"

    read = client.get(f"/api/v1/components/{body['id']}", headers=admin_headers)
    assert read.status_code == 200
    assert read.json() == body

    blank_icon = _create_component(client, admin_headers, key="blank", icon="   ")
    assert blank_icon.status_code == 201, blank_icon.text
    assert blank_icon.json()["icon"] is None

    empty_icon = _create_component(client, admin_headers, key="empty", icon="")
    assert empty_icon.status_code == 201, empty_icon.text
    assert empty_icon.json()["icon"] is None

    listing = client.get("/api/v1/components", headers=admin_headers)
    assert listing.status_code == 200
    items = listing.json()
    assert [item["id"] for item in items] == [
        body["id"],
        blank_icon.json()["id"],
        empty_icon.json()["id"],
    ]
    assert items[0]["fields"] == body["fields"]
    assert [item["usage_count"] for item in items] == [0, 0, 0]

    missing = client.get("/api/v1/components/9999", headers=admin_headers)
    assert missing.status_code == 404
    assert "9999" in missing.json()["detail"]


def test_create_component_validation_errors(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    bad_payloads = [
        {"key": "Bad_Key", "name": "X", "fields": []},
        {"key": "x" * 101, "name": "X", "fields": []},
        {"key": "ok", "name": "", "fields": []},
        {"key": "ok", "name": "X", "fields": [_field("Bad-Key", "text")]},
        {"key": "ok", "name": "X", "fields": [_field("a", "text"), _field("a", "text")]},
        {"key": "ok", "name": "X", "fields": [_field("a", "nope")]},
        {
            "key": "ok",
            "name": "X",
            "fields": [_field("t", "text", options={"nope": 1})],
        },
        {
            "key": "ok",
            "name": "X",
            "fields": [_field("model_config", "text")],
        },
        {
            "key": "ok",
            "name": "X",
            "fields": [_field("rel", "relation", options={"collection_id": 999})],
        },
        {"key": "ok", "name": "X", "fields": [], "icon": "x" * 101},
        {"key": "ok", "name": "X", "fields": [], "extra": 1},
    ]
    for payload in bad_payloads:
        response = client.post(
            "/api/v1/components", headers=admin_headers, json=payload
        )
        assert response.status_code == 422, payload
        assert isinstance(response.json()["detail"], str)


def test_create_component_duplicate_key(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    assert _create_component(client, admin_headers).status_code == 201
    duplicate = _create_component(client, admin_headers)
    assert duplicate.status_code == 409
    assert (
        duplicate.json()["detail"]
        == "Es existiert bereits ein Block mit dem Key 'hero'."
    )


def test_update_component_metadata(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    first = _create_component(
        client,
        admin_headers,
        key="hero",
        name="Hero",
        description="Alt",
        icon="star",
    ).json()
    _create_component(client, admin_headers, key="other", name="Other")

    response = client.patch(
        f"/api/v1/components/{first['id']}",
        headers=admin_headers,
        json={
            "key": "hero-new",
            "name": "Hero Neu",
            "description": "Neu",
            "icon": "  heart  ",
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["key"] == "hero-new"
    assert body["name"] == "Hero Neu"
    assert body["description"] == "Neu"
    assert body["icon"] == "heart"

    # Clearing nullable fields with explicit null and empty icon normalization.
    cleared = client.patch(
        f"/api/v1/components/{first['id']}",
        headers=admin_headers,
        json={"description": None, "icon": None},
    )
    assert cleared.status_code == 200
    assert cleared.json()["description"] is None
    assert cleared.json()["icon"] is None

    blank_icon = client.patch(
        f"/api/v1/components/{first['id']}",
        headers=admin_headers,
        json={"icon": "   "},
    )
    assert blank_icon.status_code == 200
    assert blank_icon.json()["icon"] is None

    # Updating with the unchanged key is allowed.
    same_key = client.patch(
        f"/api/v1/components/{first['id']}",
        headers=admin_headers,
        json={"key": "hero-new"},
    )
    assert same_key.status_code == 200

    # Duplicate key conflict.
    conflict = client.patch(
        f"/api/v1/components/{first['id']}",
        headers=admin_headers,
        json={"key": "other"},
    )
    assert conflict.status_code == 409
    assert (
        conflict.json()["detail"]
        == "Es existiert bereits ein Block mit dem Key 'other'."
    )

    # Explicit null is rejected for non-nullable fields.
    for field in ("key", "name", "fields"):
        null_response = client.patch(
            f"/api/v1/components/{first['id']}",
            headers=admin_headers,
            json={field: None},
        )
        assert null_response.status_code == 422, field
        assert "darf nicht null sein" in null_response.json()["detail"]

    extra = client.patch(
        f"/api/v1/components/{first['id']}",
        headers=admin_headers,
        json={"bogus": 1},
    )
    assert extra.status_code == 422

    missing = client.patch(
        "/api/v1/components/9999", headers=admin_headers, json={"name": "X"}
    )
    assert missing.status_code == 404
    assert "9999" in missing.json()["detail"]


def test_component_schema_evolution_rules(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    created = _create_component(
        client,
        admin_headers,
        key="hero",
        fields=[
            _field("heading", "text", required=True),
            _field("subtitle", "text"),
            _field("notes", "textarea"),
            _field("obsolete", "text"),
        ],
    ).json()
    component_id = created["id"]
    _, _, elements = _create_page_with_elements(
        db,
        [
            (
                ElementKind.COMPONENT,
                {
                    "component_id": component_id,
                    "data": {
                        "heading": "Hallo",
                        "subtitle": None,
                        "notes": None,
                        "obsolete": None,
                    },
                },
            )
        ],
    )

    # Removing a field with a stored value -> 409 (with component wording).
    removed_used = client.patch(
        f"/api/v1/components/{component_id}",
        headers=admin_headers,
        json={
            "fields": [
                _field("subtitle", "text"),
                _field("notes", "textarea"),
                _field("obsolete", "text"),
            ]
        },
    )
    assert removed_used.status_code == 409
    detail = removed_used.json()["detail"]
    assert "heading" in detail
    assert "Block-Instanzen" in detail
    assert (
        detail
        == "Das Feld 'heading' kann nicht entfernt werden, da Block-Instanzen "
        "einen Wert dafür gespeichert haben."
    )

    # Changing the type of a field with a stored value -> 409.
    changed_used = client.patch(
        f"/api/v1/components/{component_id}",
        headers=admin_headers,
        json={
            "fields": [
                _field("heading", "textarea", required=True),
                _field("subtitle", "text"),
                _field("notes", "textarea"),
                _field("obsolete", "text"),
            ]
        },
    )
    assert changed_used.status_code == 409
    assert "heading" in changed_used.json()["detail"]
    assert "Block-Instanzen" in changed_used.json()["detail"]

    # Removing all-null fields, changing types of empty fields, adding an
    # optional field and reordering are allowed.
    allowed = client.patch(
        f"/api/v1/components/{component_id}",
        headers=admin_headers,
        json={
            "fields": [
                _field("extra", "boolean"),
                _field("subtitle", "number"),
                _field("notes", "text"),
                _field("heading", "text", required=True),
            ]
        },
    )
    assert allowed.status_code == 200, allowed.text
    assert [field["key"] for field in allowed.json()["fields"]] == [
        "extra",
        "subtitle",
        "notes",
        "heading",
    ]
    db.expire_all()
    element = db.get(PageElement, elements[0].id)
    assert element.data == {
        "component_id": component_id,
        "data": {"heading": "Hallo", "subtitle": None, "notes": None},
    }

    # New required field is blocked while instances exist.
    new_required = client.patch(
        f"/api/v1/components/{component_id}",
        headers=admin_headers,
        json={
            "fields": [
                _field("extra", "boolean"),
                _field("subtitle", "number"),
                _field("notes", "text"),
                _field("heading", "text", required=True),
                _field("mandatory", "text", required=True),
            ]
        },
    )
    assert new_required.status_code == 409
    assert "mandatory" in new_required.json()["detail"]
    assert "Block-Instanzen" in new_required.json()["detail"]

    # Setting required=true on an empty existing field -> 409.
    set_required = client.patch(
        f"/api/v1/components/{component_id}",
        headers=admin_headers,
        json={
            "fields": [
                _field("extra", "boolean"),
                _field("subtitle", "number", required=True),
                _field("notes", "text"),
                _field("heading", "text", required=True),
            ]
        },
    )
    assert set_required.status_code == 409
    assert "subtitle" in set_required.json()["detail"]
    assert "Block-Instanzen" in set_required.json()["detail"]

    # Setting required=true on a fully populated field is allowed.
    element.data = {
        "component_id": component_id,
        "data": {"heading": "Hallo", "subtitle": 3, "notes": "x", "extra": True},
    }
    db.commit()
    set_required_ok = client.patch(
        f"/api/v1/components/{component_id}",
        headers=admin_headers,
        json={
            "fields": [
                _field("extra", "boolean"),
                _field("subtitle", "number", required=True),
                _field("notes", "text"),
                _field("heading", "text", required=True),
            ]
        },
    )
    assert set_required_ok.status_code == 200, set_required_ok.text


def test_component_new_required_field_allowed_without_instances(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    created = _create_component(client, admin_headers).json()
    response = client.patch(
        f"/api/v1/components/{created['id']}",
        headers=admin_headers,
        json={
            "fields": [
                _field("heading", "text"),
                _field("mandatory", "text", required=True),
            ]
        },
    )
    assert response.status_code == 200, response.text


def test_component_schema_evolution_choices(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    choices = [
        {"value": "beginner", "label": "Anfänger"},
        {"value": "pro", "label": "Profi"},
    ]
    three_choices = choices + [{"value": "expert", "label": "Experte"}]
    created = _create_component(
        client,
        admin_headers,
        key="feature",
        fields=[
            _field("level", "select", options={"choices": three_choices}),
            _field(
                "tags",
                "multiselect",
                options={"choices": three_choices, "min_items": 0},
            ),
        ],
    ).json()
    component_id = created["id"]
    _create_page_with_elements(
        db,
        [
            (
                ElementKind.COMPONENT,
                {
                    "component_id": component_id,
                    "data": {"level": "beginner", "tags": ["pro"]},
                },
            )
        ],
    )

    without_beginner = [c for c in three_choices if c["value"] != "beginner"]
    # Removing used choice in select -> 409.
    response = client.patch(
        f"/api/v1/components/{component_id}",
        headers=admin_headers,
        json={
            "fields": [
                _field("level", "select", options={"choices": without_beginner}),
                _field(
                    "tags",
                    "multiselect",
                    options={"choices": three_choices, "min_items": 0},
                ),
            ]
        },
    )
    assert response.status_code == 409
    assert "beginner" in response.json()["detail"]
    assert "Block-Instanzen" in response.json()["detail"]

    without_pro = [c for c in three_choices if c["value"] != "pro"]
    # Removing used choice in multiselect -> 409.
    response = client.patch(
        f"/api/v1/components/{component_id}",
        headers=admin_headers,
        json={
            "fields": [
                _field("level", "select", options={"choices": three_choices}),
                _field(
                    "tags",
                    "multiselect",
                    options={"choices": without_pro, "min_items": 0},
                ),
            ]
        },
    )
    assert response.status_code == 409
    assert "pro" in response.json()["detail"]

    # Removing unused choice is allowed (plus label/option changes).
    without_expert = [
        {"value": "beginner", "label": "Einsteiger"},
        {"value": "pro", "label": "Profi"},
    ]
    response = client.patch(
        f"/api/v1/components/{component_id}",
        headers=admin_headers,
        json={
            "fields": [
                _field("level", "select", options={"choices": without_expert}),
                _field(
                    "tags",
                    "multiselect",
                    options={"choices": without_expert, "min_items": 1},
                ),
            ]
        },
    )
    assert response.status_code == 200, response.text


def test_component_schema_evolution_validates_existing_values(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    created = _create_component(
        client,
        admin_headers,
        key="long",
        fields=[_field("heading", "text", options={"max_length": 50})],
    ).json()
    component_id = created["id"]
    _create_page_with_elements(
        db,
        [
            (
                ElementKind.COMPONENT,
                {
                    "component_id": component_id,
                    "data": {"heading": "Langer Titel"},
                },
            )
        ],
    )

    shrink = client.patch(
        f"/api/v1/components/{component_id}",
        headers=admin_headers,
        json={
            "fields": [_field("heading", "text", options={"max_length": 3})]
        },
    )
    assert shrink.status_code == 409
    detail = shrink.json()["detail"]
    assert "Die Schemaänderung ist nicht möglich:" in detail
    assert "Zeichen" in detail


def test_component_schema_evolution_ignores_other_instances(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    target = _create_component(
        client,
        admin_headers,
        key="target",
        fields=[_field("heading", "text"), _field("optional", "text")],
    ).json()
    other = _create_component(
        client, admin_headers, key="other", fields=[_field("heading", "text")]
    ).json()
    _, _, elements = _create_page_with_elements(
        db,
        [
            (
                ElementKind.COMPONENT,
                {"component_id": other["id"], "data": {"heading": "Andere"}},
            ),
            (
                ElementKind.TEXT,
                {"component_id": target["id"], "data": {"heading": "Kein Block"}},
            ),
            (ElementKind.COMPONENT, {"component_id": target["id"]}),
            (
                ElementKind.COMPONENT,
                {"component_id": target["id"], "data": "kein Objekt"},
            ),
        ],
    )

    # The other component instance and the non-component element must not
    # block changing/removing fields; missing/non-dict instance data counts as
    # an empty instance.
    response = client.patch(
        f"/api/v1/components/{target['id']}",
        headers=admin_headers,
        json={"fields": [_field("heading", "number")]},
    )
    assert response.status_code == 200, response.text
    db.expire_all()
    # Missing/non-dict instance data is tolerated but not silently rewritten.
    assert db.get(PageElement, elements[2].id).data == {
        "component_id": target["id"]
    }
    assert db.get(PageElement, elements[3].id).data == {
        "component_id": target["id"],
        "data": "kein Objekt",
    }

    # Removing an all-null field only rewrites instances with dict data.
    response = client.patch(
        f"/api/v1/components/{target['id']}",
        headers=admin_headers,
        json={"fields": [_field("heading", "number")]},
    )
    assert response.status_code == 200, response.text
    with_dict = PageElement(
        page_id=elements[0].page_id,
        slot_key="main",
        position=10,
        kind=ElementKind.COMPONENT,
        data={"component_id": target["id"], "data": {"heading": None, "extra": None}},
    )
    db.add(with_dict)
    db.commit()
    db.refresh(with_dict)
    assert client.patch(
        f"/api/v1/components/{target['id']}",
        headers=admin_headers,
        json={
            "fields": [
                _field("heading", "number"),
                _field("extra", "text"),
            ]
        },
    ).status_code == 200
    removed = client.patch(
        f"/api/v1/components/{target['id']}",
        headers=admin_headers,
        json={"fields": [_field("heading", "number")]},
    )
    assert removed.status_code == 200, removed.text
    db.expire_all()
    assert db.get(PageElement, with_dict.id).data == {
        "component_id": target["id"],
        "data": {"heading": None},
    }
    assert db.get(PageElement, elements[2].id).data == {
        "component_id": target["id"]
    }
    assert db.get(PageElement, elements[3].id).data == {
        "component_id": target["id"],
        "data": "kein Objekt",
    }


def test_component_usage_count(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    first = _create_component(client, admin_headers, key="first").json()
    second = _create_component(client, admin_headers, key="second").json()
    _create_page_with_elements(
        db,
        [
            (
                ElementKind.COMPONENT,
                {"component_id": first["id"], "data": {"heading": "A"}},
            ),
            (
                ElementKind.COMPONENT,
                {"component_id": first["id"], "data": {"heading": "B"}},
            ),
            (
                ElementKind.TEXT,
                {"component_id": first["id"], "data": {"heading": "X"}},
            ),
            (
                ElementKind.COMPONENT,
                {"component_id": second["id"], "data": {"heading": "C"}},
            ),
        ],
    )

    listing = client.get("/api/v1/components", headers=admin_headers)
    assert listing.status_code == 200
    assert [item["usage_count"] for item in listing.json()] == [2, 1]

    read_first = client.get(
        f"/api/v1/components/{first['id']}", headers=admin_headers
    )
    assert read_first.status_code == 200
    assert read_first.json()["usage_count"] == 2

    read_second = client.get(
        f"/api/v1/components/{second['id']}", headers=admin_headers
    )
    assert read_second.status_code == 200
    assert read_second.json()["usage_count"] == 1


def test_delete_component_unused(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    created = _create_component(client, admin_headers).json()
    # A non-component element referencing the component id does not count.
    _create_page_with_elements(
        db,
        [
            (
                ElementKind.TEXT,
                {"component_id": created["id"], "data": {"heading": "X"}},
            )
        ],
    )
    response = client.delete(
        f"/api/v1/components/{created['id']}", headers=admin_headers
    )
    assert response.status_code == 204
    assert db.get(Component, created["id"]) is None
    missing = client.delete(
        f"/api/v1/components/{created['id']}", headers=admin_headers
    )
    assert missing.status_code == 404


def test_delete_component_blocked_by_page_element(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    created = _create_component(client, admin_headers).json()
    _, page, elements = _create_page_with_elements(
        db,
        [
            (
                ElementKind.COMPONENT,
                {"component_id": created["id"], "data": {"heading": "Hallo"}},
            )
        ],
    )
    response = client.delete(
        f"/api/v1/components/{created['id']}", headers=admin_headers
    )
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert "Der Block kann nicht gelöscht werden" in detail
    assert page.title in detail
    assert f"Block-Element {elements[0].id}" in detail


def test_delete_component_blocked_by_layout_whitelist(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    created = _create_component(client, admin_headers).json()
    other = _create_component(client, admin_headers, key="other").json()
    layout = Layout(
        key="standard",
        name="Standard",
        slots=[
            {
                "key": "main",
                "label": "Hauptbereich",
                "allowed_kinds": ["component"],
                "allowed_component_ids": [created["id"]],
                "max_elements": None,
            },
            {
                "key": "aside",
                "label": "Seite",
                "allowed_kinds": ["component"],
                "allowed_component_ids": [other["id"]],
                "max_elements": None,
            },
            {
                "key": "all",
                "label": "Alle",
                "allowed_kinds": ["component"],
                "allowed_component_ids": None,
                "max_elements": None,
            },
        ],
    )
    db.add(layout)
    db.commit()

    response = client.delete(
        f"/api/v1/components/{created['id']}", headers=admin_headers
    )
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert "Layout 'Standard'" in detail
    assert "Bereich 'main'" in detail
    assert "aside" not in detail

    # Removing the component from the whitelist unblocks deletion.
    layout.slots = [
        {
            "key": "main",
            "label": "Hauptbereich",
            "allowed_kinds": ["component"],
            "allowed_component_ids": [],
            "max_elements": None,
        }
    ]
    db.commit()
    deleted = client.delete(
        f"/api/v1/components/{created['id']}", headers=admin_headers
    )
    assert deleted.status_code == 204


def test_component_integrity_errors_are_mapped_to_409(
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
            "/api/v1/components",
            headers=admin_headers,
            json={"key": "race", "name": "Race", "fields": []},
        )
    assert response.status_code == 409
    assert "race" in response.json()["detail"]

    created = _create_component(client, admin_headers, key="existing").json()
    with patch.object(
        conftest,
        "TestingSessionLocal",
        side_effect=lambda: CommitFailingSession(original_factory()),
    ):
        response = client.patch(
            f"/api/v1/components/{created['id']}",
            headers=admin_headers,
            json={"name": "Neu"},
        )
    assert response.status_code == 409
    assert response.json()["detail"] == (
        "Der Block konnte nicht gespeichert werden. Bitte prüfe Key und Referenzen."
    )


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


def test_component_delete_integrity_error_is_409(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    created = _create_component(client, admin_headers, key="racy").json()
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
            f"/api/v1/components/{created['id']}", headers=admin_headers
        )
    assert response.status_code == 409
    assert "Referenzen" in response.json()["detail"]
    assert calls["rollback"] == 1
    db.expire_all()
    assert db.get(Component, created["id"]) is not None


def test_component_ids_are_bounded(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    too_large = 2_147_483_648
    assert (
        client.get(
            f"/api/v1/components/{too_large}", headers=admin_headers
        ).status_code
        == 422
    )
    assert (
        client.patch(
            f"/api/v1/components/{too_large}",
            headers=admin_headers,
            json={"name": "X"},
        ).status_code
        == 422
    )
    assert (
        client.delete(
            f"/api/v1/components/{too_large}", headers=admin_headers
        ).status_code
        == 422
    )


def test_component_limits_blank_names_and_fields(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    blank_create = client.post(
        "/api/v1/components",
        headers=admin_headers,
        json={"key": "blank", "name": "   ", "fields": []},
    )
    assert blank_create.status_code == 422
    assert "Name darf nicht leer sein" in blank_create.json()["detail"]

    created = _create_component(
        client, admin_headers, key="trim", name="  Trim  "
    ).json()
    assert created["name"] == "Trim"
    blank_update = client.patch(
        f"/api/v1/components/{created['id']}",
        headers=admin_headers,
        json={"name": "   "},
    )
    assert blank_update.status_code == 422

    too_many_fields = client.post(
        "/api/v1/components",
        headers=admin_headers,
        json={
            "key": "many",
            "name": "Many",
            "fields": [_field(f"f{i}", "text") for i in range(101)],
        },
    )
    assert too_many_fields.status_code == 422
    assert (
        too_many_fields.json()["detail"]
        == "fields: darf höchstens 100 Einträge enthalten."
    )


def test_component_update_integrity_error_message(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    created = _create_component(client, admin_headers, key="existing").json()
    with _commit_failing_session():
        response = client.patch(
            f"/api/v1/components/{created['id']}",
            headers=admin_headers,
            json={"name": "Neu"},
        )
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail == (
        "Der Block konnte nicht gespeichert werden. Bitte prüfe Key und Referenzen."
    )


def test_component_references_tolerate_malformed_data(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    created = _create_component(client, admin_headers, key="hero").json()
    _, _, elements = _create_page_with_elements(
        db,
        [
            (
                ElementKind.COMPONENT,
                {"component_id": str(created["id"]), "data": {}},
            ),
            (
                ElementKind.COMPONENT,
                {"component_id": created["id"], "data": "kein Objekt"},
            ),
        ],
    )
    layout = Layout(
        key="weird",
        name="Weird",
        slots=[{"key": "main", "label": "Main"}, "kaputt"],
    )
    db.add(layout)
    db.commit()

    # String component ids in corrupt rows match by text; non-dict slots and
    # instance data do not crash reference checks.
    blocked = client.delete(
        f"/api/v1/components/{created['id']}", headers=admin_headers
    )
    assert blocked.status_code == 409
    assert f"Block-Element {elements[0].id}" in blocked.json()["detail"]
    assert f"Block-Element {elements[1].id}" in blocked.json()["detail"]

    usage = client.get(
        f"/api/v1/components/{created['id']}", headers=admin_headers
    )
    assert usage.status_code == 200
    assert usage.json()["usage_count"] == 2


def test_component_fields_empty_removes_all_fields_from_instances(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    created = _create_component(
        client,
        admin_headers,
        key="hero",
        fields=[_field("heading", "text"), _field("optional", "text")],
    ).json()
    _, _, elements = _create_page_with_elements(
        db,
        [
            (
                ElementKind.COMPONENT,
                {
                    "component_id": created["id"],
                    "data": {"heading": None, "optional": None},
                },
            )
        ],
    )
    response = client.patch(
        f"/api/v1/components/{created['id']}",
        headers=admin_headers,
        json={"fields": []},
    )
    assert response.status_code == 200, response.text
    db.expire_all()
    assert db.get(PageElement, elements[0].id).data == {
        "component_id": created["id"],
        "data": {},
    }


def test_component_get_returns_legacy_fields(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    legacy = Component(
        key="legacy",
        name="Legacy",
        fields=[
            {
                "key": "heading",
                "label": "Heading",
                "type": "text",
                "legacy_flag": True,
                "options": "kaputt",
            },
            {
                "key": "body",
                "label": "Body",
                "type": "richtext",
                "required": "yes",
                "help_text": 5,
            },
            "kaputt",
        ],
    )
    db.add(legacy)
    db.commit()
    db.refresh(legacy)

    read = client.get(f"/api/v1/components/{legacy.id}", headers=admin_headers)
    assert read.status_code == 200, read.text
    fields = read.json()["fields"]
    assert fields[0]["key"] == "heading"
    assert fields[0]["options"] == {}
    assert fields[0]["required"] is False
    assert fields[1]["key"] == "body"
    # Only a real boolean True counts as required; legacy strings are ignored.
    assert fields[1]["required"] is False
    assert fields[1]["help_text"] is None
    assert fields[2] == {
        "key": "",
        "label": "",
        "type": "text",
        "required": False,
        "help_text": None,
        "default": None,
        "options": {},
    }

    listing = client.get("/api/v1/components", headers=admin_headers)
    assert listing.status_code == 200
    assert listing.json()[0]["fields"] == fields


def test_component_list_pagination_and_legacy_top_level_fields(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    for key in ("a", "b", "c"):
        assert _create_component(client, admin_headers, key=key).status_code == 201
    page = client.get("/api/v1/components?limit=1&offset=1", headers=admin_headers)
    assert page.status_code == 200
    assert [item["key"] for item in page.json()] == ["b"]

    legacy = Component(key="legacy-top", name="Legacy", fields="kaputt")
    db.add(legacy)
    db.commit()
    db.refresh(legacy)
    read = client.get(f"/api/v1/components/{legacy.id}", headers=admin_headers)
    assert read.status_code == 200
    assert read.json()["fields"] == []
    patched = client.patch(
        f"/api/v1/components/{legacy.id}",
        headers=admin_headers,
        json={"name": "Neu"},
    )
    assert patched.status_code == 200
    assert patched.json()["fields"] == []
