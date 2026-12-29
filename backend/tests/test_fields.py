"""Unit tests for field definition validation and dynamic entry validation."""
import pytest
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models import Collection, CollectionEntry, Media
from app.schemas.collection import FieldDefinition
from app.services.fields import (
    compile_entry_model,
    validate_entry_data,
    validate_field_definitions,
    validate_title_slug_fields,
)


def _field(key: str, ftype: str, **extra) -> dict:
    data = {"key": key, "label": key.title(), "type": ftype}
    data.update(extra)
    return data


def _collection(db: Session, fields: list[dict], **extra) -> Collection:
    collection = Collection(
        key=extra.pop("key", "courses"),
        name=extra.pop("name", "Kurse"),
        fields=validate_field_definitions(fields, db, **extra) if fields else [],
    )
    db.add(collection)
    db.commit()
    db.refresh(collection)
    return collection


def _all_fields() -> list[dict]:
    return [
        _field("title", "text", required=True, options={"max_length": 20}),
        _field("body", "textarea", options={"max_length": 50}),
        _field("html", "richtext"),
        _field("price", "number", options={"min": 0, "max": 100}),
        _field("count", "number", options={"integer": True, "min": 1}),
        _field("active", "boolean"),
        _field("day", "date"),
        _field("stamp", "datetime"),
        _field(
            "level",
            "select",
            options={
                "choices": [
                    {"value": "beginner", "label": "Anfänger"},
                    {"value": "pro", "label": "Profi"},
                ]
            },
        ),
        _field(
            "tags",
            "multiselect",
            options={
                "choices": [
                    {"value": "a", "label": "A"},
                    {"value": "b", "label": "B"},
                ],
                "min_items": 1,
                "max_items": 2,
            },
        ),
        _field("image", "media"),
    ]


def test_validate_field_definitions_normalizes_defaults(db: Session) -> None:
    fields = validate_field_definitions(
        [
            FieldDefinition(key="title", label=" Titel ", type="text"),
            {"key": "body", "label": "Text", "type": "textarea"},
            _field(
                "rel",
                "relation",
                options={"collection_id": 1, "multiple": True},
            ),
        ],
        db,
        self_collection_id=1,
    )
    assert fields[0] == {
        "key": "title",
        "label": "Titel",
        "type": "text",
        "required": False,
        "help_text": None,
        "default": None,
        "options": {},
    }
    assert fields[1]["options"] == {}
    assert fields[2]["options"] == {"collection_id": 1, "multiple": True}


def test_validate_field_definitions_rejects_bad_inputs(db: Session) -> None:
    cases = [
        "not-a-list",
        [123],
        [{"key": "Bad-Key", "label": "X", "type": "text"}],
        [{"key": "ok", "label": "  ", "type": "text"}],
        [{"key": "ok", "label": "X", "type": "unknown"}],
        [_field("a", "text"), _field("a", "textarea")],
        [_field("a", "text", options={"bogus": 1})],
        [_field("a", "text", options={"max_length": 0})],
        [_field("a", "text", options={"max_length": True})],
        [_field("a", "number", options={"integer": "yes"})],
        [_field("a", "number", options={"min": "1"})],
        [_field("a", "number", options={"min": 5, "max": 1})],
        [_field("a", "select", options={})],
        [_field("a", "select", options={"choices": []})],
        [_field("a", "select", options={"choices": ["x"]})],
        [_field("a", "select", options={"choices": [{"value": "x", "label": "X", "extra": 1}]})],
        [_field("a", "select", options={"choices": [{"value": "", "label": "X"}]})],
        [_field("a", "select", options={"choices": [{"value": "x", "label": ""}]})],
        [
            _field(
                "a",
                "select",
                options={
                    "choices": [
                        {"value": "x", "label": "X"},
                        {"value": "x", "label": "Y"},
                    ]
                },
            )
        ],
        [_field("a", "multiselect", options={"choices": [{"value": "x", "label": "X"}], "min_items": -1})],
        [
            _field(
                "a",
                "multiselect",
                options={
                    "choices": [{"value": "x", "label": "X"}],
                    "min_items": 2,
                    "max_items": 1,
                },
            )
        ],
        [_field("a", "relation", options={})],
        [_field("a", "relation", options={"collection_id": "1"})],
        [_field("a", "relation", options={"collection_id": 999})],
        [_field("a", "relation", options={"collection_id": 1, "multiple": "yes"})],
    ]
    for case in cases:
        with pytest.raises(HTTPException) as exc_info:
            if case == "not-a-list":
                validate_field_definitions(case, db)  # type: ignore[arg-type]
            elif case == [123]:
                validate_field_definitions(case, db)  # type: ignore[list-item]
            else:
                validate_field_definitions(case, db, self_collection_id=1)
        assert exc_info.value.status_code == 422


def test_validate_field_definitions_defaults(db: Session) -> None:
    media = Media(
        filename="a.png", content_type="image/png", size_bytes=1
    )
    db.add(media)
    db.commit()
    db.refresh(media)

    fields = validate_field_definitions(
        [
            _field("title", "text", default="  Hallo  "),
            _field("count", "number", default=3, options={"integer": True}),
            _field("html", "richtext", default="<p>x</p><script>bad()</script>"),
            _field("image", "media", default=media.id),
            _field(
                "tags",
                "multiselect",
                default=["a"],
                options={"choices": [{"value": "a", "label": "A"}]},
            ),
        ],
        db,
    )
    assert fields[0]["default"] == "Hallo"
    assert fields[1]["default"] == 3
    assert "script" not in fields[2]["default"]
    assert fields[3]["default"] == media.id
    assert fields[4]["default"] == ["a"]

    bad_defaults = [
        _field("a", "text", default="   "),
        _field("a", "text", default="x" * 300),
        _field("a", "number", default="5"),
        _field("a", "media", default=9999),
        _field(
            "a",
            "select",
            default="nope",
            options={"choices": [{"value": "x", "label": "X"}]},
        ),
    ]
    for field in bad_defaults:
        with pytest.raises(HTTPException) as exc_info:
            validate_field_definitions([field], db)
        assert exc_info.value.status_code == 422


def test_validate_title_slug_fields() -> None:
    fields = [
        {"key": "title", "type": "text"},
        {"key": "body", "type": "textarea"},
        {"key": "count", "type": "number"},
    ]
    validate_title_slug_fields(fields, None, None)
    validate_title_slug_fields(fields, "title", "title")
    validate_title_slug_fields(fields, "body", None)

    for title, slug in [("count", None), ("missing", None), ("title", "body"), ("title", "count")]:
        with pytest.raises(HTTPException) as exc_info:
            validate_title_slug_fields(fields, title, slug, status_code=409)
        assert exc_info.value.status_code == 409


def test_validate_entry_data_all_types(db: Session) -> None:
    media = Media(filename="m.png", content_type="image/png", size_bytes=1)
    db.add(media)
    db.commit()
    db.refresh(media)
    target = _collection(db, [_field("name", "text")], key="locations", name="Orte")
    entry = CollectionEntry(collection_id=target.id, data={"name": "Berlin"})
    db.add(entry)
    db.commit()
    db.refresh(entry)

    fields = _all_fields() + [
        _field(
            "location",
            "relation",
            options={"collection_id": target.id},
        ),
        _field(
            "locations",
            "relation",
            options={"collection_id": target.id, "multiple": True},
        ),
    ]
    collection = _collection(db, fields)

    data = validate_entry_data(
        db,
        collection,
        {
            "title": "  Kurs  ",
            "body": "Text",
            "html": '<p onclick="x()">Hi</p><script>alert(1)</script>',
            "price": 9.5,
            "count": 2,
            "active": True,
            "day": "2026-12-29",
            "stamp": "2026-12-29T12:00:00+02:00",
            "level": "beginner",
            "tags": ["a", "b"],
            "image": media.id,
            "location": entry.id,
            "locations": [entry.id],
        },
    )
    assert data["title"] == "Kurs"
    assert data["html"] == "<p>Hi</p>"
    assert data["stamp"] == "2026-12-29T10:00:00Z"
    assert data["body"] == "Text"
    assert data["image"] == media.id


def test_validate_entry_data_defaults_and_datetime_z(db: Session) -> None:
    collection = _collection(
        db,
        [
            _field("title", "text", default="Standard"),
            _field("stamp", "datetime"),
        ],
    )
    data = validate_entry_data(db, collection, {"stamp": "2026-12-29T10:00:00Z"})
    assert data == {"title": "Standard", "stamp": "2026-12-29T10:00:00Z"}
    data = validate_entry_data(db, collection, {"title": "  ", "stamp": None})
    assert data == {"title": None, "stamp": None}


def test_validate_entry_data_rejects_unknown_and_invalid(db: Session) -> None:
    media = Media(filename="m.png", content_type="image/png", size_bytes=1)
    db.add(media)
    db.commit()
    db.refresh(media)
    target = _collection(db, [_field("name", "text")], key="locations", name="Orte")
    entry = CollectionEntry(collection_id=target.id, data={"name": "Berlin"})
    db.add(entry)
    db.commit()
    db.refresh(entry)

    collection = _collection(
        db,
        _all_fields()
        + [
            _field("location", "relation", options={"collection_id": target.id}),
            _field(
                "locations",
                "relation",
                options={"collection_id": target.id, "multiple": True},
            ),
        ],
    )

    # Unknown key and non-dict payload.
    with pytest.raises(HTTPException) as exc_info:
        validate_entry_data(db, collection, {"unknown": 1})
    assert exc_info.value.status_code == 422
    assert "unknown" in exc_info.value.detail
    with pytest.raises(HTTPException) as exc_info:
        validate_entry_data(db, collection, ["nope"])  # type: ignore[arg-type]
    assert exc_info.value.status_code == 422

    invalid_payloads = [
        {"title": None},
        {"title": ""},
        {"title": 5},
        {"title": "x" * 21},
        {"title": "ok", "body": 1},
        {"title": "ok", "html": 1},
        {"title": "ok", "price": "5"},
        {"title": "ok", "price": True},
        {"title": "ok", "price": float("inf")},
        {"title": "ok", "price": -1},
        {"title": "ok", "price": 101},
        {"title": "ok", "count": 1.5},
        {"title": "ok", "count": 0},
        {"title": "ok", "active": "true"},
        {"title": "ok", "day": "29.12.2026"},
        {"title": "ok", "day": "2026-02-30"},
        {"title": "ok", "stamp": 123},
        {"title": "ok", "stamp": "not-a-date"},
        {"title": "ok", "stamp": "2026-12-29T10:00:00"},
        {"title": "ok", "level": "nope"},
        {"title": "ok", "level": 1},
        {"title": "ok", "tags": "a"},
        {"title": "ok", "tags": ["nope"]},
        {"title": "ok", "tags": ["a", "a"]},
        {"title": "ok", "tags": []},
        {"title": "ok", "tags": ["a", "b", "a"]},
        {"title": "ok", "image": "1"},
        {"title": "ok", "image": 9999},
        {"title": "ok", "location": [entry.id]},
        {"title": "ok", "location": 9999},
        {"title": "ok", "locations": entry.id},
        {"title": "ok", "locations": ["x"]},
        {"title": "ok", "locations": [entry.id, entry.id]},
        {"title": "ok", "locations": [9999]},
    ]
    for payload in invalid_payloads:
        with pytest.raises(HTTPException) as exc_info:
            validate_entry_data(db, collection, payload)
        assert exc_info.value.status_code == 422, payload


def test_validate_entry_data_required_multiselect_and_relation(db: Session) -> None:
    target = _collection(db, [], key="locations", name="Orte")
    collection = _collection(
        db,
        [
            _field(
                "tags",
                "multiselect",
                required=True,
                options={"choices": [{"value": "a", "label": "A"}]},
            ),
            _field(
                "locations",
                "relation",
                required=True,
                options={"collection_id": target.id, "multiple": True},
            ),
        ],
    )
    for payload in [{"tags": [], "locations": []}, {"tags": None, "locations": None}]:
        with pytest.raises(HTTPException) as exc_info:
            validate_entry_data(db, collection, payload)
        assert exc_info.value.status_code == 422


def test_validate_entry_data_max_items_and_textarea_length(db: Session) -> None:
    collection = _collection(
        db,
        [
            _field("body", "textarea", options={"max_length": 5}),
            _field(
                "tags",
                "multiselect",
                options={
                    "choices": [
                        {"value": "a", "label": "A"},
                        {"value": "b", "label": "B"},
                        {"value": "c", "label": "C"},
                    ],
                    "max_items": 1,
                },
            ),
        ],
    )
    with pytest.raises(HTTPException):
        validate_entry_data(db, collection, {"body": "zu lang"})
    with pytest.raises(HTTPException):
        validate_entry_data(db, collection, {"tags": ["a", "b"]})
    # Empty optional strings become null.
    assert validate_entry_data(db, collection, {"body": "   "}) == {
        "body": None,
        "tags": None,
    }


def test_compile_entry_model_is_cached() -> None:
    fields = [
        {
            "key": "title",
            "label": "Titel",
            "type": "text",
            "required": False,
            "help_text": None,
            "default": None,
            "options": {},
        }
    ]
    first = compile_entry_model(fields)
    second = compile_entry_model(fields)
    assert first is second
    assert first.model_validate({"title": "  Hi  "}).title == "Hi"


def test_validate_field_definitions_type_change_options_crossing(db: Session) -> None:
    # Field definition conversion when options contain select keys but type
    # changed is covered by the schema rules tests.
    fields = validate_field_definitions(
        [
            _field("a", "text", options={"max_length": 10}),
            _field("b", "number", options={"min": 1, "max": 10, "integer": False}),
            _field(
                "c",
                "multiselect",
                options={
                    "choices": [{"value": "x", "label": "X"}],
                    "max_items": 5,
                },
            ),
        ],
        db,
    )
    assert fields[1]["options"] == {"integer": False, "min": 1, "max": 10}


def test_schema_rules_removed_choice_used_by_select_only(db: Session) -> None:
    from fastapi import HTTPException

    from app.services.fields import validate_field_definitions
    from app.services.schema_rules import check_schema_update

    fields = validate_field_definitions(
        [
            _field(
                "level",
                "select",
                options={
                    "choices": [
                        {"value": "a", "label": "A"},
                        {"value": "b", "label": "B"},
                    ]
                },
            )
        ],
        db,
    )
    collection = Collection(key="c", name="C", fields=fields)
    db.add(collection)
    db.commit()
    db.refresh(collection)
    db.add(
        CollectionEntry(
            collection_id=collection.id,
            data={"level": "b"},
        )
    )
    db.commit()
    new_fields = validate_field_definitions(
        [
            _field(
                "level",
                "select",
                options={"choices": [{"value": "a", "label": "A"}]},
            )
        ],
        db,
    )
    with pytest.raises(HTTPException) as exc_info:
        check_schema_update(db, collection, new_fields, None, None)
    assert exc_info.value.status_code == 409
    assert "b" in exc_info.value.detail


def test_validate_field_definitions_label_too_long(db: Session) -> None:
    with pytest.raises(HTTPException) as exc_info:
        validate_field_definitions(
            [{"key": "a", "label": "x" * 256, "type": "text"}], db
        )
    assert exc_info.value.status_code == 422


def test_validate_field_definitions_extra_key_and_generic_message(db: Session) -> None:
    with pytest.raises(HTTPException) as exc_info:
        validate_field_definitions(
            [{"key": "a", "label": "A", "type": "text", "bogus": 1}], db
        )
    assert exc_info.value.status_code == 422
    assert "bogus" in exc_info.value.detail


def test_safe_field_definitions_and_field_options_tolerate_legacy() -> None:
    from app.services.fields import field_options, safe_field_definitions

    assert safe_field_definitions("kaputt") == []
    assert safe_field_definitions(None) == []
    assert safe_field_definitions([{"key": "a"}, "kaputt", 3]) == [{"key": "a"}]
    assert field_options({"options": "kaputt"}) == {}
    assert field_options({"options": {"x": 1}}) == {"x": 1}
    assert field_options({}) == {}


def test_field_choices_tolerates_malformed_choices() -> None:
    from app.services.fields import field_choices

    assert field_choices({"options": "kaputt"}) == []
    assert field_choices({"options": {"choices": "kaputt"}}) == []
    assert field_choices({"options": {"choices": 5}}) == []
    assert field_choices(
        {"options": {"choices": [{"value": "a", "label": "A"}, "x", 3, {"value": 1}]}}
    ) == [{"value": "a", "label": "A"}]
    assert field_choices({}) == []
