"""Collection endpoint tests: CRUD, field validation, schema evolution, delete guards."""
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.enums import ContentStatus, ElementKind
from app.models import (
    Collection,
    CollectionEntry,
    Component,
    Layout,
    Page,
    PageElement,
)


def _field(key: str, ftype: str, **extra) -> dict:
    data = {"key": key, "label": key.title(), "type": ftype}
    data.update(extra)
    return data


def _create_collection(
    client: TestClient,
    headers: dict[str, str],
    key: str = "courses",
    fields: list[dict] | None = None,
    **extra,
):
    payload = {
        "key": key,
        "name": extra.pop("name", "Kurse"),
        "fields": fields if fields is not None else [_field("title", "text")],
    }
    payload.update(extra)
    return client.post("/api/v1/collections", headers=headers, json=payload)


def test_collections_auth_and_roles(
    client: TestClient, admin_headers: dict[str, str], editor_headers: dict[str, str]
) -> None:
    assert client.get("/api/v1/collections").status_code == 401
    assert _create_collection(client, {}).status_code == 401

    # Editors can read, but not write.
    assert client.get("/api/v1/collections", headers=editor_headers).status_code == 200
    assert _create_collection(client, editor_headers).status_code == 403

    created = _create_collection(client, admin_headers)
    assert created.status_code == 201
    collection_id = created.json()["id"]

    assert (
        client.get(
            f"/api/v1/collections/{collection_id}", headers=editor_headers
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/v1/collections/{collection_id}",
            headers=editor_headers,
            json={"name": "X"},
        ).status_code
        == 403
    )
    assert (
        client.delete(
            f"/api/v1/collections/{collection_id}", headers=editor_headers
        ).status_code
        == 403
    )


def test_create_and_read_collection(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    fields = [
        _field("title", "text", required=True, options={"max_length": 120}),
        _field("body", "richtext", help_text="Beschreibung"),
        _field("slug", "text"),
    ]
    response = _create_collection(
        client,
        admin_headers,
        key="courses",
        name="Kurse",
        description="Alle Kurse",
        title_field="title",
        slug_field="slug",
        fields=fields,
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["key"] == "courses"
    assert body["name"] == "Kurse"
    assert body["description"] == "Alle Kurse"
    assert body["title_field"] == "title"
    assert body["slug_field"] == "slug"
    assert body["entry_count"] == 0
    assert body["fields"][0]["options"] == {"max_length": 120}
    assert body["fields"][1]["help_text"] == "Beschreibung"
    assert body["fields"][2]["options"] == {}

    read = client.get(f"/api/v1/collections/{body['id']}", headers=admin_headers)
    assert read.status_code == 200
    assert read.json() == body

    missing = client.get("/api/v1/collections/9999", headers=admin_headers)
    assert missing.status_code == 404
    assert "9999" in missing.json()["detail"]


def test_create_collection_validation_errors(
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
            "fields": [_field("a", "text")],
            "title_field": "missing",
        },
        {
            "key": "ok",
            "name": "X",
            "fields": [_field("a", "textarea")],
            "slug_field": "a",
        },
        {
            "key": "ok",
            "name": "X",
            "fields": [_field("a", "relation", options={"collection_id": 999})],
        },
    ]
    for payload in bad_payloads:
        response = client.post(
            "/api/v1/collections", headers=admin_headers, json=payload
        )
        assert response.status_code == 422, payload


def test_create_collection_duplicate_key(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    assert _create_collection(client, admin_headers).status_code == 201
    duplicate = _create_collection(client, admin_headers)
    assert duplicate.status_code == 409
    assert "courses" in duplicate.json()["detail"]


def test_collection_self_relation_and_list_entry_count(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    # Self-reference is allowed during creation: create without relation,
    # then patch in a self-relation.
    created = _create_collection(client, admin_headers).json()
    collection_id = created["id"]
    response = client.patch(
        f"/api/v1/collections/{collection_id}",
        headers=admin_headers,
        json={
            "fields": [
                _field("title", "text"),
                _field(
                    "related",
                    "relation",
                    options={"collection_id": collection_id, "multiple": True},
                ),
            ]
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["fields"][1]["options"]["collection_id"] == collection_id

    # Self-relation blocks deleting the collection.
    blocked = client.delete(
        f"/api/v1/collections/{collection_id}", headers=admin_headers
    )
    assert blocked.status_code == 409
    assert "Kurse" in blocked.json()["detail"]


def test_create_collection_with_self_relation_not_possible_without_id(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    # collection_id 1 does not exist yet when creating the first collection.
    response = _create_collection(
        client,
        admin_headers,
        fields=[
            _field("rel", "relation", options={"collection_id": 1}),
        ],
    )
    assert response.status_code == 422
    assert "existiert nicht" in response.json()["detail"]


def test_list_collections_with_entry_counts(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    first = _create_collection(client, admin_headers, key="courses").json()
    second = _create_collection(client, admin_headers, key="locations").json()
    db.add_all(
        [
            CollectionEntry(collection_id=first["id"], data={"title": "A"}),
            CollectionEntry(collection_id=first["id"], data={"title": "B"}),
        ]
    )
    db.commit()

    response = client.get("/api/v1/collections", headers=admin_headers)
    assert response.status_code == 200
    items = response.json()
    assert [item["id"] for item in items] == [first["id"], second["id"]]
    assert [item["entry_count"] for item in items] == [2, 0]


def test_update_collection_metadata(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    first = _create_collection(client, admin_headers, key="courses").json()
    _create_collection(client, admin_headers, key="locations")

    response = client.patch(
        f"/api/v1/collections/{first['id']}",
        headers=admin_headers,
        json={
            "key": "kurse",
            "name": "Kurse neu",
            "description": "Beschreibung",
            "title_field": "title",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["key"] == "kurse"
    assert body["name"] == "Kurse neu"
    assert body["description"] == "Beschreibung"
    assert body["title_field"] == "title"

    # Duplicate key conflict.
    conflict = client.patch(
        f"/api/v1/collections/{first['id']}",
        headers=admin_headers,
        json={"key": "locations"},
    )
    assert conflict.status_code == 409

    # Invalid title/slug field without changing fields.
    invalid_title = client.patch(
        f"/api/v1/collections/{first['id']}",
        headers=admin_headers,
        json={"title_field": "missing"},
    )
    assert invalid_title.status_code == 422
    invalid_slug = client.patch(
        f"/api/v1/collections/{first['id']}",
        headers=admin_headers,
        json={"slug_field": "missing"},
    )
    assert invalid_slug.status_code == 422

    missing = client.patch(
        "/api/v1/collections/9999", headers=admin_headers, json={"name": "X"}
    )
    assert missing.status_code == 404


def test_schema_evolution_add_remove_and_rename_rules(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    created = _create_collection(
        client,
        admin_headers,
        fields=[
            _field("title", "text", required=True),
            _field("subtitle", "text"),
            _field("notes", "textarea"),
            _field("obsolete", "text"),
        ],
    ).json()
    collection_id = created["id"]
    db.add(
        CollectionEntry(
            collection_id=collection_id,
            data={"title": "A", "subtitle": None, "notes": None, "obsolete": None},
        )
    )
    db.commit()

    # Removing a field with a stored value -> 409.
    removed_used = client.patch(
        f"/api/v1/collections/{collection_id}",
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
    assert "title" in removed_used.json()["detail"]

    # Changing the type of a field with a stored value -> 409.
    changed_used = client.patch(
        f"/api/v1/collections/{collection_id}",
        headers=admin_headers,
        json={
            "fields": [
                _field("title", "textarea", required=True),
                _field("subtitle", "text"),
                _field("notes", "textarea"),
                _field("obsolete", "text"),
            ]
        },
    )
    assert changed_used.status_code == 409
    assert "title" in changed_used.json()["detail"]

    # Removing all-null fields, changing types of all-null fields, adding an
    # optional field and reordering are allowed.
    allowed = client.patch(
        f"/api/v1/collections/{collection_id}",
        headers=admin_headers,
        json={
            "fields": [
                _field("extra", "boolean"),
                _field("subtitle", "number"),
                _field("notes", "text"),
                _field("title", "text", required=True),
            ]
        },
    )
    assert allowed.status_code == 200, allowed.text
    assert [field["key"] for field in allowed.json()["fields"]] == [
        "extra",
        "subtitle",
        "notes",
        "title",
    ]
    db.expire_all()
    entry = db.query(CollectionEntry).filter_by(collection_id=collection_id).one()
    assert entry.data == {"title": "A", "subtitle": None, "notes": None}

    # New required field is blocked while entries exist.
    new_required = client.patch(
        f"/api/v1/collections/{collection_id}",
        headers=admin_headers,
        json={
            "fields": [
                _field("extra", "boolean"),
                _field("subtitle", "number"),
                _field("notes", "text"),
                _field("title", "text", required=True),
                _field("mandatory", "text", required=True),
            ]
        },
    )
    assert new_required.status_code == 409
    assert "mandatory" in new_required.json()["detail"]

    # Setting required=true on an empty existing field -> 409.
    set_required = client.patch(
        f"/api/v1/collections/{collection_id}",
        headers=admin_headers,
        json={
            "fields": [
                _field("extra", "boolean"),
                _field("subtitle", "number", required=True),
                _field("notes", "text"),
                _field("title", "text", required=True),
            ]
        },
    )
    assert set_required.status_code == 409
    assert "subtitle" in set_required.json()["detail"]

    # Setting required=true on a fully populated field is allowed.
    entry.data = {"title": "A", "subtitle": 3, "notes": "x", "extra": True}
    db.commit()
    set_required_ok = client.patch(
        f"/api/v1/collections/{collection_id}",
        headers=admin_headers,
        json={
            "fields": [
                _field("extra", "boolean"),
                _field("subtitle", "number", required=True),
                _field("notes", "text"),
                _field("title", "text", required=True),
            ]
        },
    )
    assert set_required_ok.status_code == 200


def test_schema_evolution_new_required_field_allowed_without_entries(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    created = _create_collection(client, admin_headers).json()
    response = client.patch(
        f"/api/v1/collections/{created['id']}",
        headers=admin_headers,
        json={
            "fields": [
                _field("title", "text"),
                _field("mandatory", "text", required=True),
            ]
        },
    )
    assert response.status_code == 200


def test_schema_evolution_choices(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    choices = [
        {"value": "beginner", "label": "Anfänger"},
        {"value": "pro", "label": "Profi"},
    ]
    three_choices = choices + [{"value": "expert", "label": "Experte"}]
    created = _create_collection(
        client,
        admin_headers,
        fields=[
            _field("level", "select", options={"choices": three_choices}),
            _field(
                "tags",
                "multiselect",
                options={"choices": three_choices, "min_items": 0},
            ),
        ],
    ).json()
    collection_id = created["id"]
    db.add(
        CollectionEntry(
            collection_id=collection_id,
            data={"level": "beginner", "tags": ["pro"]},
        )
    )
    db.commit()

    without_beginner = [c for c in three_choices if c["value"] != "beginner"]
    # Removing used choice in select -> 409.
    response = client.patch(
        f"/api/v1/collections/{collection_id}",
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

    without_pro = [c for c in three_choices if c["value"] != "pro"]
    # Removing used choice in multiselect -> 409.
    response = client.patch(
        f"/api/v1/collections/{collection_id}",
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
        f"/api/v1/collections/{collection_id}",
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
    assert response.status_code == 200

    # Changing a select field's type (no values stored) is allowed.
    empty_coll = _create_collection(
        client,
        admin_headers,
        key="empty",
        fields=[_field("level", "select", options={"choices": choices})],
    ).json()
    changed = client.patch(
        f"/api/v1/collections/{empty_coll['id']}",
        headers=admin_headers,
        json={"fields": [_field("level", "text")]},
    )
    assert changed.status_code == 200


def test_schema_evolution_validates_existing_values_against_new_schema(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    created = _create_collection(
        client,
        admin_headers,
        fields=[
            _field("title", "text", options={"max_length": 50}),
            _field("level", "select", options={"choices": [{"value": "a", "label": "A"}]}),
        ],
    ).json()
    collection_id = created["id"]
    db.add(
        CollectionEntry(
            collection_id=collection_id,
            data={"title": "Langer Titel", "level": "a"},
        )
    )
    db.commit()

    shrink = client.patch(
        f"/api/v1/collections/{collection_id}",
        headers=admin_headers,
        json={
            "fields": [
                _field("title", "text", options={"max_length": 3}),
                _field("level", "select", options={"choices": [{"value": "a", "label": "A"}]}),
            ]
        },
    )
    assert shrink.status_code == 409
    assert "max_length" in shrink.json()["detail"] or "Zeichen" in shrink.json()["detail"]


def test_schema_evolution_title_and_slug_field_rules(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    created = _create_collection(
        client,
        admin_headers,
        fields=[_field("title", "text"), _field("count", "number")],
        title_field="title",
    ).json()
    collection_id = created["id"]

    # Changing title_field to a number field via fields patch -> 409.
    response = client.patch(
        f"/api/v1/collections/{collection_id}",
        headers=admin_headers,
        json={
            "title_field": "count",
            "fields": [_field("title", "text"), _field("count", "number")],
        },
    )
    assert response.status_code == 409

    # Removing the title field while still set as title_field -> 409.
    response = client.patch(
        f"/api/v1/collections/{collection_id}",
        headers=admin_headers,
        json={"fields": [_field("count", "number")]},
    )
    assert response.status_code == 409

    # Clearing title_field and removing the field works.
    response = client.patch(
        f"/api/v1/collections/{collection_id}",
        headers=admin_headers,
        json={"title_field": None, "fields": [_field("count", "number")]},
    )
    assert response.status_code == 200
    assert response.json()["title_field"] is None


def test_delete_collection_cascades_entries(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    created = _create_collection(client, admin_headers).json()
    db.add(
        CollectionEntry(collection_id=created["id"], data={"title": "A"})
    )
    db.commit()

    response = client.delete(
        f"/api/v1/collections/{created['id']}", headers=admin_headers
    )
    assert response.status_code == 204
    assert db.query(CollectionEntry).count() == 0
    missing = client.delete(
        f"/api/v1/collections/{created['id']}", headers=admin_headers
    )
    assert missing.status_code == 404


def test_delete_collection_blocked_by_relation_field(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    target = _create_collection(client, admin_headers, key="locations").json()
    _create_collection(
        client,
        admin_headers,
        key="courses",
        fields=[
            _field("title", "text"),
            _field(
                "location",
                "relation",
                options={"collection_id": target["id"]},
            ),
        ],
    )
    response = client.delete(
        f"/api/v1/collections/{target['id']}", headers=admin_headers
    )
    assert response.status_code == 409
    assert "courses" in response.json()["detail"]


def test_delete_collection_blocked_by_component_relation(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    target = _create_collection(client, admin_headers, key="locations").json()
    db.add(
        Component(
            key="hero",
            name="Hero",
            fields=[
                {
                    "key": "location",
                    "label": "Ort",
                    "type": "relation",
                    "required": False,
                    "help_text": None,
                    "default": None,
                    "options": {"collection_id": target["id"], "multiple": False},
                }
            ],
        )
    )
    db.commit()
    response = client.delete(
        f"/api/v1/collections/{target['id']}", headers=admin_headers
    )
    assert response.status_code == 409
    assert "Hero" in response.json()["detail"]


def test_delete_collection_blocked_by_page_elements(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    collection = _create_collection(client, admin_headers).json()
    layout = Layout(key="standard", name="Standard", slots=[])
    db.add(layout)
    db.commit()
    db.refresh(layout)
    page = Page(
        title="Start",
        slug="start",
        layout_id=layout.id,
        status=ContentStatus.DRAFT,
    )
    db.add(page)
    db.commit()
    db.refresh(page)
    db.add(
        PageElement(
            page_id=page.id,
            slot_key="main",
            position=0,
            kind=ElementKind.COLLECTION,
            data={"collection_id": collection["id"]},
        )
    )
    db.commit()

    response = client.delete(
        f"/api/v1/collections/{collection['id']}", headers=admin_headers
    )
    assert response.status_code == 409
    assert "Start" in response.json()["detail"]


def test_delete_collection_blocked_by_component_non_relation(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    target = _create_collection(client, admin_headers, key="locations").json()
    other = _create_collection(client, admin_headers, key="courses").json()
    db.add(
        Component(
            key="text",
            name="Text",
            fields=[
                {
                    "key": "heading",
                    "label": "Überschrift",
                    "type": "text",
                    "required": False,
                    "help_text": None,
                    "default": None,
                    "options": {},
                },
                {
                    "key": "other",
                    "label": "Andere",
                    "type": "relation",
                    "required": False,
                    "help_text": None,
                    "default": None,
                    "options": {"collection_id": other["id"], "multiple": False},
                },
            ],
        )
    )
    db.commit()
    response = client.delete(
        f"/api/v1/collections/{target['id']}", headers=admin_headers
    )
    assert response.status_code == 204


def test_collection_name_is_stripped_and_extra_fields_rejected(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    blank = _create_collection(client, admin_headers, key="blank", name="   ")
    assert blank.status_code == 422
    assert "Name darf nicht leer sein" in blank.json()["detail"]

    created = _create_collection(
        client, admin_headers, key="trim", name="  Kurse  "
    )
    assert created.status_code == 201
    assert created.json()["name"] == "Kurse"

    blank_update = client.patch(
        f"/api/v1/collections/{created.json()['id']}",
        headers=admin_headers,
        json={"name": "   "},
    )
    assert blank_update.status_code == 422

    extra_create = client.post(
        "/api/v1/collections",
        headers=admin_headers,
        json={"key": "extra", "name": "Extra", "fields": [], "bogus": 1},
    )
    assert extra_create.status_code == 422
    assert "bogus" in extra_create.json()["detail"]

    extra_update = client.patch(
        f"/api/v1/collections/{created.json()['id']}",
        headers=admin_headers,
        json={"bogus": 1},
    )
    assert extra_update.status_code == 422


def test_collection_fields_limit(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    response = client.post(
        "/api/v1/collections",
        headers=admin_headers,
        json={
            "key": "many",
            "name": "Many",
            "fields": [_field(f"f{i}", "text") for i in range(101)],
        },
    )
    assert response.status_code == 422
    assert (
        response.json()["detail"]
        == "fields: darf höchstens 100 Einträge enthalten."
    )


def test_collection_list_pagination(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    for key in ("a", "b", "c"):
        assert _create_collection(client, admin_headers, key=key).status_code == 201
    page = client.get("/api/v1/collections?limit=1&offset=1", headers=admin_headers)
    assert page.status_code == 200
    assert [item["key"] for item in page.json()] == ["b"]
