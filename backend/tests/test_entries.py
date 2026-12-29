"""Entry endpoint tests: CRUD, validation, slugs, search/sort, delete guards."""
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.enums import ContentStatus, ElementKind
from app.models import (
    CollectionEntry,
    Layout,
    Media,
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
    response = client.post("/api/v1/collections", headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def test_entries_auth_and_collection_404(
    client: TestClient, admin_headers: dict[str, str], editor_headers: dict[str, str]
) -> None:
    assert client.get("/api/v1/collections/1/entries").status_code == 401
    assert (
        client.get("/api/v1/collections/9999/entries", headers=editor_headers).status_code
        == 404
    )
    collection = _create_collection(client, admin_headers)
    cid = collection["id"]
    assert (
        client.post(
            f"/api/v1/collections/{cid}/entries", json={"data": {"title": "A"}}
        ).status_code
        == 401
    )
    assert (
        client.get(f"/api/v1/collections/{cid}/entries/9999", headers=editor_headers).status_code
        == 404
    )


def test_create_entry_basic_and_defaults(
    client: TestClient, admin_headers: dict[str, str], editor_headers: dict[str, str]
) -> None:
    collection = _create_collection(
        client,
        admin_headers,
        fields=[
            _field("title", "text", required=True),
            _field("subtitle", "text"),
            _field("active", "boolean", default=True),
            _field("html", "richtext"),
        ],
    )
    cid = collection["id"]
    response = client.post(
        f"/api/v1/collections/{cid}/entries",
        headers=editor_headers,
        json={
            "data": {
                "title": "  Erster Kurs  ",
                "html": '<p onclick="x()">Hallo</p><script>bad()</script>',
            }
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["collection_id"] == cid
    assert body["status"] == "draft"
    assert body["slug"] is None
    assert body["published_at"] is None
    assert body["data"] == {
        "title": "Erster Kurs",
        "subtitle": None,
        "active": True,
        "html": "<p>Hallo</p>",
    }
    assert body["created_at"] and body["updated_at"]

    read = client.get(
        f"/api/v1/collections/{cid}/entries/{body['id']}", headers=editor_headers
    )
    assert read.status_code == 200
    assert read.json() == body

    # Empty body uses defaults.
    empty = client.post(
        f"/api/v1/collections/{cid}/entries", headers=editor_headers, json={}
    )
    assert empty.status_code == 422
    assert "title" in empty.json()["detail"]


def test_create_entry_published_sets_published_at(
    client: TestClient, admin_headers: dict[str, str], editor_headers: dict[str, str]
) -> None:
    collection = _create_collection(client, admin_headers)
    response = client.post(
        f"/api/v1/collections/{collection['id']}/entries",
        headers=editor_headers,
        json={"data": {"title": "Live"}, "status": "published"},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "published"
    assert body["published_at"] is not None


def test_create_entry_validation_errors(
    client: TestClient, admin_headers: dict[str, str], editor_headers: dict[str, str]
) -> None:
    target = _create_collection(client, admin_headers, key="locations")
    collection = _create_collection(
        client,
        admin_headers,
        fields=[
            _field("title", "text", required=True),
            _field("count", "number", options={"integer": True, "min": 1}),
            _field(
                "location",
                "relation",
                options={"collection_id": target["id"]},
            ),
        ],
    )
    cid = collection["id"]
    bad_payloads = [
        {"data": {"title": "A", "unknown": 1}},
        {"data": {"title": "A", "count": "x"}},
        {"data": {"title": "A", "count": 0}},
        {"data": {"title": "A", "location": 9999}},
        {"data": {"title": "A"}, "status": "archived"},
        {"data": []},
    ]
    for payload in bad_payloads:
        response = client.post(
            f"/api/v1/collections/{cid}/entries",
            headers=editor_headers,
            json=payload,
        )
        assert response.status_code == 422, payload


def test_entry_media_and_relation_validation(
    client: TestClient, admin_headers: dict[str, str], editor_headers: dict[str, str], db: Session
) -> None:
    media = Media(filename="x.png", content_type="image/png", size_bytes=1)
    db.add(media)
    db.commit()
    db.refresh(media)
    target = _create_collection(client, admin_headers, key="locations")
    location = client.post(
        f"/api/v1/collections/{target['id']}/entries",
        headers=editor_headers,
        json={"data": {"title": "Berlin"}},
    ).json()
    collection = _create_collection(
        client,
        admin_headers,
        fields=[
            _field("title", "text"),
            _field("image", "media"),
            _field(
                "location",
                "relation",
                options={"collection_id": target["id"]},
            ),
            _field(
                "locations",
                "relation",
                options={"collection_id": target["id"], "multiple": True},
            ),
        ],
    )
    cid = collection["id"]
    ok = client.post(
        f"/api/v1/collections/{cid}/entries",
        headers=editor_headers,
        json={
            "data": {
                "title": "Kurs",
                "image": media.id,
                "location": location["id"],
                "locations": [location["id"]],
            }
        },
    )
    assert ok.status_code == 201
    assert ok.json()["data"]["image"] == media.id

    missing_media = client.post(
        f"/api/v1/collections/{cid}/entries",
        headers=editor_headers,
        json={"data": {"title": "Kurs", "image": 9999}},
    )
    assert missing_media.status_code == 422
    assert "Medium" in missing_media.json()["detail"]

    wrong_collection = client.post(
        f"/api/v1/collections/{cid}/entries",
        headers=editor_headers,
        json={"data": {"title": "Kurs", "location": 9999}},
    )
    assert wrong_collection.status_code == 422
    assert "Eintrag" in wrong_collection.json()["detail"]


def test_entry_slug_derivation_and_uniqueness(
    client: TestClient, admin_headers: dict[str, str], editor_headers: dict[str, str]
) -> None:
    collection = _create_collection(
        client,
        admin_headers,
        fields=[_field("title", "text"), _field("slug", "text")],
        title_field="title",
        slug_field="slug",
    )
    cid = collection["id"]

    def create(data: dict, slug: str | None = None):
        payload: dict = {"data": data}
        if slug is not None:
            payload["slug"] = slug
        return client.post(
            f"/api/v1/collections/{cid}/entries",
            headers=editor_headers,
            json=payload,
        )

    first = create({"title": "A", "slug": "Über Kurse"})
    assert first.status_code == 201
    assert first.json()["slug"] == "ueber-kurse"

    second = create({"title": "B", "slug": "Über Kurse"})
    assert second.status_code == 201
    assert second.json()["slug"] == "ueber-kurse-2"

    third = create({"title": "C", "slug": "Über Kurse"})
    assert third.json()["slug"] == "ueber-kurse-3"

    # Explicit payload slug overrides the derived slug.
    explicit = create({"title": "D", "slug": "Eigener"}, slug="Mein Slug")
    assert explicit.status_code == 201
    assert explicit.json()["slug"] == "mein-slug"

    # Duplicate explicit slug -> 409.
    duplicate = create({"title": "E", "slug": "x"}, slug="Mein Slug")
    assert duplicate.status_code == 409
    assert "mein-slug" in duplicate.json()["detail"]

    # Empty explicit slug -> 422.
    empty = create({"title": "F", "slug": "x"}, slug="!!!")
    assert empty.status_code == 422

    # Entry without a slug field value gets no slug.
    no_slug = create({"title": "G", "slug": None})
    assert no_slug.status_code == 201
    assert no_slug.json()["slug"] is None

    # Without slug_field, explicit slug is slugified and unique.
    plain = _create_collection(
        client, admin_headers, key="plain", fields=[_field("title", "text")]
    )
    pcid = plain["id"]
    r1 = client.post(
        f"/api/v1/collections/{pcid}/entries",
        headers=editor_headers,
        json={"data": {"title": "A"}, "slug": "Nur Titel"},
    )
    assert r1.status_code == 201
    assert r1.json()["slug"] == "nur-titel"
    r2 = client.post(
        f"/api/v1/collections/{pcid}/entries",
        headers=editor_headers,
        json={"data": {"title": "A"}, "slug": "Nur Titel"},
    )
    assert r2.status_code == 409


def test_entry_update_partial_data_and_slug(
    client: TestClient, admin_headers: dict[str, str], editor_headers: dict[str, str]
) -> None:
    collection = _create_collection(
        client,
        admin_headers,
        fields=[
            _field("title", "text", required=True),
            _field("count", "number", default=1),
            _field("slug", "text"),
        ],
        slug_field="slug",
    )
    cid = collection["id"]
    created = client.post(
        f"/api/v1/collections/{cid}/entries",
        headers=editor_headers,
        json={"data": {"title": "A", "slug": "eins"}},
    ).json()
    entry_id = created["id"]
    url = f"/api/v1/collections/{cid}/entries/{entry_id}"

    # Partial data is merged with existing data before validation.
    response = client.patch(
        url, headers=editor_headers, json={"data": {"count": 5}}
    )
    assert response.status_code == 200
    assert response.json()["data"] == {"title": "A", "count": 5, "slug": "eins"}
    assert response.json()["slug"] == "eins"

    # Replacing the slug field re-derives the slug (unique suffix).
    other = client.post(
        f"/api/v1/collections/{cid}/entries",
        headers=editor_headers,
        json={"data": {"title": "B", "slug": "zwei"}},
    ).json()
    response = client.patch(
        url, headers=editor_headers, json={"data": {"slug": "zwei"}}
    )
    assert response.status_code == 200
    assert response.json()["slug"] == "zwei-2"

    # Explicit slug change with conflict -> 409, same slug ok.
    conflict = client.patch(
        url, headers=editor_headers, json={"slug": other["slug"]}
    )
    assert conflict.status_code == 409
    same = client.patch(url, headers=editor_headers, json={"slug": "zwei-2"})
    assert same.status_code == 200
    changed = client.patch(url, headers=editor_headers, json={"slug": "Neu Slug"})
    assert changed.status_code == 200
    assert changed.json()["slug"] == "neu-slug"

    # slug null re-derives from data.
    reset = client.patch(url, headers=editor_headers, json={"slug": None})
    assert reset.status_code == 200
    assert reset.json()["slug"] == "zwei-2"

    # Invalid partial data -> 422; unknown key -> 422.
    bad = client.patch(url, headers=editor_headers, json={"data": {"count": "x"}})
    assert bad.status_code == 422
    unknown = client.patch(url, headers=editor_headers, json={"data": {"nope": 1}})
    assert unknown.status_code == 422

    missing = client.patch(
        f"/api/v1/collections/{cid}/entries/9999",
        headers=editor_headers,
        json={"data": {"title": "X"}},
    )
    assert missing.status_code == 404


def test_entry_status_transitions(
    client: TestClient, admin_headers: dict[str, str], editor_headers: dict[str, str]
) -> None:
    collection = _create_collection(client, admin_headers)
    cid = collection["id"]
    created = client.post(
        f"/api/v1/collections/{cid}/entries",
        headers=editor_headers,
        json={"data": {"title": "A"}},
    ).json()
    url = f"/api/v1/collections/{cid}/entries/{created['id']}"

    published = client.patch(url, headers=editor_headers, json={"status": "published"})
    assert published.status_code == 200
    published_at = published.json()["published_at"]
    assert published_at is not None

    # Publishing again keeps published_at stable.
    again = client.patch(url, headers=editor_headers, json={"status": "published"})
    assert again.json()["published_at"] == published_at

    draft = client.patch(url, headers=editor_headers, json={"status": "draft"})
    assert draft.json()["status"] == "draft"
    assert draft.json()["published_at"] is None

    # Unchanged status leaves data alone.
    untouched = client.patch(url, headers=editor_headers, json={"data": {"title": "B"}})
    assert untouched.status_code == 200


def test_entry_list_filter_search_sort_pagination(
    client: TestClient, admin_headers: dict[str, str], editor_headers: dict[str, str]
) -> None:
    collection = _create_collection(
        client,
        admin_headers,
        fields=[_field("title", "text"), _field("count", "number")],
        title_field="title",
    )
    cid = collection["id"]
    url = f"/api/v1/collections/{cid}/entries"
    entries = []
    for title, count, status in [
        ("Alpha Kurs", 3, "draft"),
        ("Beta Kurs", 1, "published"),
        ("Gamma Kurs", 2, "published"),
    ]:
        response = client.post(
            url,
            headers=editor_headers,
            json={"data": {"title": title, "count": count}, "status": status},
        )
        assert response.status_code == 201
        entries.append(response.json())

    all_items = client.get(url, headers=editor_headers).json()
    assert [item["id"] for item in all_items] == [e["id"] for e in entries]

    published = client.get(f"{url}?status=published", headers=editor_headers).json()
    assert [item["id"] for item in published] == [entries[1]["id"], entries[2]["id"]]

    search = client.get(f"{url}?q=beta", headers=editor_headers).json()
    assert [item["id"] for item in search] == [entries[1]["id"]]

    sorted_desc = client.get(f"{url}?sort=count:desc", headers=editor_headers).json()
    assert [item["data"]["count"] for item in sorted_desc] == [3, 2, 1]

    sorted_slug = client.get(f"{url}?sort=slug:asc", headers=editor_headers).json()
    assert len(sorted_slug) == 3

    sorted_created = client.get(f"{url}?sort=created_at:desc", headers=editor_headers)
    assert sorted_created.status_code == 200

    paged = client.get(f"{url}?limit=1&offset=2", headers=editor_headers).json()
    assert [item["id"] for item in paged] == [entries[2]["id"]]

    for bad_sort in ["title", "title:up", "unknown:asc"]:
        response = client.get(f"{url}?sort={bad_sort}", headers=editor_headers)
        assert response.status_code == 422

    bad_status = client.get(f"{url}?status=archived", headers=editor_headers)
    assert bad_status.status_code == 422

    # Without title_field, q is ignored (no error).
    plain = _create_collection(
        client, admin_headers, key="plain", fields=[_field("title", "text")]
    )
    assert (
        client.get(
            f"/api/v1/collections/{plain['id']}/entries?q=test",
            headers=editor_headers,
        ).status_code
        == 200
    )


def test_entry_wrong_collection_returns_404(
    client: TestClient, admin_headers: dict[str, str], editor_headers: dict[str, str]
) -> None:
    first = _create_collection(client, admin_headers, key="courses")
    second = _create_collection(client, admin_headers, key="locations")
    entry = client.post(
        f"/api/v1/collections/{first['id']}/entries",
        headers=editor_headers,
        json={"data": {"title": "A"}},
    ).json()

    for method, kwargs in [
        ("get", {}),
        ("patch", {"json": {"data": {"title": "B"}}}),
        ("delete", {}),
    ]:
        response = getattr(client, method)(
            f"/api/v1/collections/{second['id']}/entries/{entry['id']}",
            headers=editor_headers,
            **kwargs,
        )
        assert response.status_code == 404, method
        assert "Eintrag" in response.json()["detail"]

    missing = client.delete(
        f"/api/v1/collections/{first['id']}/entries/9999",
        headers=editor_headers,
    )
    assert missing.status_code == 404


def test_delete_entry_and_blocked_by_collection_item(
    client: TestClient, admin_headers: dict[str, str], editor_headers: dict[str, str], db: Session
) -> None:
    collection = _create_collection(client, admin_headers)
    cid = collection["id"]
    entry = client.post(
        f"/api/v1/collections/{cid}/entries",
        headers=editor_headers,
        json={"data": {"title": "A"}},
    ).json()
    entry2 = client.post(
        f"/api/v1/collections/{cid}/entries",
        headers=editor_headers,
        json={"data": {"title": "B"}},
    ).json()

    # Unreferenced entry can be deleted.
    deleted = client.delete(
        f"/api/v1/collections/{cid}/entries/{entry2['id']}", headers=editor_headers
    )
    assert deleted.status_code == 204
    assert (
        client.get(
            f"/api/v1/collections/{cid}/entries/{entry2['id']}",
            headers=editor_headers,
        ).status_code
        == 404
    )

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
            kind=ElementKind.COLLECTION_ITEM,
            data={"collection_id": cid, "entry_id": entry["id"]},
        )
    )
    db.commit()

    blocked = client.delete(
        f"/api/v1/collections/{cid}/entries/{entry['id']}", headers=editor_headers
    )
    assert blocked.status_code == 409
    assert "Start" in blocked.json()["detail"]


def test_delete_entry_blocked_by_relation_fields(
    client: TestClient, admin_headers: dict[str, str], editor_headers: dict[str, str]
) -> None:
    locations = _create_collection(client, admin_headers, key="locations")
    courses = _create_collection(
        client,
        admin_headers,
        key="courses",
        fields=[
            _field("title", "text"),
            _field(
                "location",
                "relation",
                options={"collection_id": locations["id"]},
            ),
            _field(
                "more_locations",
                "relation",
                options={"collection_id": locations["id"], "multiple": True},
            ),
        ],
    )
    location = client.post(
        f"/api/v1/collections/{locations['id']}/entries",
        headers=editor_headers,
        json={"data": {"title": "Berlin"}},
    ).json()
    other_location = client.post(
        f"/api/v1/collections/{locations['id']}/entries",
        headers=editor_headers,
        json={"data": {"title": "Hamburg"}},
    ).json()
    course = client.post(
        f"/api/v1/collections/{courses['id']}/entries",
        headers=editor_headers,
        json={
            "data": {
                "title": "Kurs",
                "location": location["id"],
                "more_locations": [location["id"], other_location["id"]],
            }
        },
    )
    assert course.status_code == 201

    blocked = client.delete(
        f"/api/v1/collections/{locations['id']}/entries/{location['id']}",
        headers=editor_headers,
    )
    assert blocked.status_code == 409
    assert "courses" in blocked.json()["detail"]

    # Single relation blocks too.
    single = client.post(
        f"/api/v1/collections/{courses['id']}/entries",
        headers=editor_headers,
        json={"data": {"title": "Nur einer", "location": other_location["id"]}},
    )
    assert single.status_code == 201
    blocked_single = client.delete(
        f"/api/v1/collections/{locations['id']}/entries/{other_location['id']}",
        headers=editor_headers,
    )
    assert blocked_single.status_code == 409
    assert "location" in blocked_single.json()["detail"]

    # Self-relation blocks deleting an entry referenced by another entry of the
    # same collection (and not by itself).
    self_coll = _create_collection(client, admin_headers, key="self")
    self_ref = client.patch(
        f"/api/v1/collections/{self_coll['id']}",
        headers=admin_headers,
        json={
            "fields": [
                _field("title", "text"),
                _field(
                    "parent",
                    "relation",
                    options={"collection_id": self_coll["id"]},
                ),
            ]
        },
    )
    assert self_ref.status_code == 200
    parent = client.post(
        f"/api/v1/collections/{self_coll['id']}/entries",
        headers=editor_headers,
        json={"data": {"title": "Parent"}},
    ).json()
    child = client.post(
        f"/api/v1/collections/{self_coll['id']}/entries",
        headers=editor_headers,
        json={"data": {"title": "Child", "parent": parent["id"]}},
    ).json()
    assert child["data"]["parent"] == parent["id"]
    blocked_self = client.delete(
        f"/api/v1/collections/{self_coll['id']}/entries/{parent['id']}",
        headers=editor_headers,
    )
    assert blocked_self.status_code == 409
    # Self-reference of an entry to itself does not block deletion.
    child2 = client.post(
        f"/api/v1/collections/{self_coll['id']}/entries",
        headers=editor_headers,
        json={"data": {"title": "Self"}},
    ).json()
    client.patch(
        f"/api/v1/collections/{self_coll['id']}/entries/{child2['id']}",
        headers=editor_headers,
        json={"data": {"parent": child2["id"]}},
    )
    assert (
        client.delete(
            f"/api/v1/collections/{self_coll['id']}/entries/{child2['id']}",
            headers=editor_headers,
        ).status_code
        == 204
    )


def test_entry_delete_ignores_unrelated_collection_relations(
    client: TestClient, admin_headers: dict[str, str], editor_headers: dict[str, str]
) -> None:
    locations = _create_collection(client, admin_headers, key="locations")
    courses = _create_collection(
        client,
        admin_headers,
        key="courses",
        fields=[
            _field("title", "text"),
            _field(
                "location",
                "relation",
                options={"collection_id": locations["id"]},
            ),
        ],
    )
    location = client.post(
        f"/api/v1/collections/{locations['id']}/entries",
        headers=editor_headers,
        json={"data": {"title": "Berlin"}},
    ).json()
    course = client.post(
        f"/api/v1/collections/{courses['id']}/entries",
        headers=editor_headers,
        json={"data": {"title": "Kurs"}},
    ).json()
    # Course is not referenced by anything.
    response = client.delete(
        f"/api/v1/collections/{courses['id']}/entries/{course['id']}",
        headers=editor_headers,
    )
    assert response.status_code == 204
    # Location entry has no relation pointing at it (course had null).
    response = client.delete(
        f"/api/v1/collections/{locations['id']}/entries/{location['id']}",
        headers=editor_headers,
    )
    assert response.status_code == 204


def test_entry_db_row_created_directly(
    client: TestClient, admin_headers: dict[str, str], editor_headers: dict[str, str], db: Session
) -> None:
    collection = _create_collection(client, admin_headers)
    entry = CollectionEntry(
        collection_id=collection["id"], data={"title": "Direkt"}
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    response = client.get(
        f"/api/v1/collections/{collection['id']}/entries/{entry.id}",
        headers=editor_headers,
    )
    assert response.status_code == 200
    assert response.json()["data"] == {"title": "Direkt"}


def test_entry_update_without_data_only_status(
    client: TestClient, admin_headers: dict[str, str], editor_headers: dict[str, str]
) -> None:
    collection = _create_collection(client, admin_headers)
    cid = collection["id"]
    entry = client.post(
        f"/api/v1/collections/{cid}/entries",
        headers=editor_headers,
        json={"data": {"title": "A"}},
    ).json()
    response = client.patch(
        f"/api/v1/collections/{cid}/entries/{entry['id']}",
        headers=editor_headers,
        json={},
    )
    assert response.status_code == 200
    assert response.json()["data"] == {"title": "A"}


def test_schema_rules_required_with_empty_string_and_list(
    client: TestClient, admin_headers: dict[str, str], db: Session
) -> None:
    from app.models import Collection
    from app.services.schema_rules import check_schema_update

    from fastapi import HTTPException
    import pytest

    collection = _create_collection(
        client,
        admin_headers,
        fields=[
            _field("title", "text"),
            _field("tags", "multiselect", options={"choices": [{"value": "a", "label": "A"}]}),
        ],
    )
    db.add(
        CollectionEntry(
            collection_id=collection["id"],
            data={"title": "   ", "tags": []},
        )
    )
    db.commit()
    model = db.get(Collection, collection["id"])
    new_fields = [
        {**field, "required": True}
        for field in model.fields
    ]
    for field in new_fields:
        with pytest.raises(HTTPException) as exc_info:
            check_schema_update(
                db,
                model,
                [
                    {**f, "required": f["key"] == field["key"]}
                    for f in model.fields
                ],
                None,
                None,
            )
        assert exc_info.value.status_code == 409
