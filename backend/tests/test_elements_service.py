"""Service tests for page elements: validation, slot constraints, publish, positions."""
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.orm import Session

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
from app.schemas.element import (
    ElementCreate,
    ElementOut,
    ElementReorder,
    ElementUpdate,
)
from app.schemas.page import (
    PageCreate,
    PageDetailOut,
    PageOut,
    PageUpdate,
    PreviewTokenOut,
)
from app.services import fields as fields_service
from app.services.elements import (
    COLLECTION_ELEMENT_DEFAULT_LIMIT,
    COLLECTION_ELEMENT_MAX_LIMIT,
    MAX_DISPLAY_LENGTH,
    MAX_ELEMENT_HTML_LENGTH,
    MAX_IMAGE_TEXT_LENGTH,
    check_layout_switch,
    delete_element,
    ensure_component_allowed,
    ensure_max_elements,
    ensure_slot_kind,
    get_slot,
    insert_element,
    move_element,
    page_elements_sorted,
    reorder_elements,
    validate_element_data,
    validate_element_write,
    validate_page_for_publish,
)
from app.services.fields import validate_field_value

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


def _media(db: Session, filename: str = "a.png") -> Media:
    media = Media(filename=filename, content_type="image/png", size_bytes=1)
    db.add(media)
    db.commit()
    db.refresh(media)
    return media


def _component(db: Session, key: str = "hero", fields: list[dict] | None = None) -> Component:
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


def _collection(db: Session, key: str = "courses", fields: list[dict] | None = None) -> Collection:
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


def _entry(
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


def _layout(db: Session, slots: list | None = None, key: str = "standard") -> Layout:
    layout = Layout(
        key=key,
        name=key.title(),
        slots=slots if slots is not None else [_slot()],
    )
    db.add(layout)
    db.commit()
    db.refresh(layout)
    return layout


def _page(db: Session, layout: Layout, slug: str = "start") -> Page:
    page = Page(
        title="Start",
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
    data: dict | str | None = None,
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


def _positions(elements: list[PageElement]) -> list[tuple[int, int]]:
    return [(element.id, element.position) for element in elements]


def _detail(exc_info: pytest.ExceptionInfo[HTTPException]) -> str:
    assert isinstance(exc_info.value.detail, str)
    return exc_info.value.detail


# --- validate_field_value ------------------------------------------------------


def test_validate_field_value_success_and_normalization(db: Session) -> None:
    media = _media(db)
    target = _collection(db, key="locations", fields=[_field("name", "text")])
    entry = _entry(db, target)

    text_field = _field("title", "text")
    assert validate_field_value(db, text_field, "  Hallo  ") == "Hallo"
    assert validate_field_value(db, _field("n", "number"), 5) == 5
    assert validate_field_value(db, _field("b", "boolean"), True) is True
    assert validate_field_value(db, _field("m", "media"), media.id) == media.id
    rel = _field("loc", "relation", options={"collection_id": target.id})
    assert validate_field_value(db, rel, entry.id) == entry.id


def test_validate_field_value_rejects_empty_and_invalid(db: Session) -> None:
    media = _media(db)
    target = _collection(db, key="locations", fields=[_field("name", "text")])
    rel = _field("loc", "relation", options={"collection_id": target.id})

    for field, value, key in [
        (_field("title", "text"), None, "title"),
        (_field("title", "text"), "   ", "title"),
        (
            _field(
                "tags",
                "multiselect",
                options={"choices": [{"value": "a", "label": "A"}]},
            ),
            [],
            "tags",
        ),
    ]:
        with pytest.raises(HTTPException) as exc_info:
            validate_field_value(db, field, value)
        assert exc_info.value.status_code == 422
        assert _detail(exc_info) == f"Feld '{key}': darf nicht leer sein."

    with pytest.raises(HTTPException) as exc_info:
        validate_field_value(db, _field("n", "number"), "keine Zahl")
    assert exc_info.value.status_code == 422
    assert _detail(exc_info) == "Feld 'n': muss eine Zahl sein."

    # OverflowError is mapped to 422 as well (huge int with max bound check).
    with pytest.raises(HTTPException) as exc_info:
        validate_field_value(
            db, _field("n", "number", options={"max": 10}), 10**400
        )
    assert exc_info.value.status_code == 422
    assert _detail(exc_info).startswith("Feld 'n':")

    # Missing/non-string key falls back to an empty key string.
    with pytest.raises(HTTPException) as exc_info:
        validate_field_value(db, {"type": "number", "options": {}}, "x")
    assert _detail(exc_info) == "Feld '': muss eine Zahl sein."
    with pytest.raises(HTTPException) as exc_info:
        validate_field_value(db, {"key": 5, "type": "text"}, "   ")
    assert _detail(exc_info) == "Feld '': darf nicht leer sein."

    # Media and relation references are checked in the database.
    with pytest.raises(HTTPException) as exc_info:
        validate_field_value(db, _field("m", "media"), 9999)
    assert _detail(exc_info) == "Feld 'm': Medium mit der ID 9999 existiert nicht."
    assert validate_field_value(db, _field("m", "media"), media.id) == media.id
    with pytest.raises(HTTPException) as exc_info:
        validate_field_value(db, rel, 9999)
    assert _detail(exc_info) == (
        "Feld 'loc': Eintrag mit der ID 9999 existiert nicht in der Zielsammlung."
    )


def test_validate_field_value_strips_value_error_prefix(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken_validator(_field_def: dict):
        def validate(_value):
            raise ValueError("Value error, kaputt.")

        return validate

    monkeypatch.setattr(fields_service, "_build_value_validator", broken_validator)
    with pytest.raises(HTTPException) as exc_info:
        validate_field_value(db, _field("x", "text"), "v")
    assert exc_info.value.status_code == 422
    assert _detail(exc_info) == "Feld 'x': kaputt."


# --- Element schemas -----------------------------------------------------------


def test_element_create_schema() -> None:
    payload = ElementCreate(
        slot_key="  main  ",
        kind="text",
        data={"html": "<p>x</p>"},
        position=0,
    )
    assert payload.slot_key == "main"
    assert payload.kind == ElementKind.TEXT
    assert payload.position == 0
    assert ElementCreate(slot_key="main", kind="image", data={}).position is None

    invalid = [
        {"slot_key": "   ", "kind": "text", "data": {}},
        {"slot_key": "", "kind": "text", "data": {}},
        {"slot_key": "x" * 101, "kind": "text", "data": {}},
        {"slot_key": "main", "kind": "nope", "data": {}},
        {"slot_key": "main", "kind": "text", "data": []},
        {"slot_key": "main", "kind": "text", "data": {}, "position": -1},
        {"slot_key": "main", "kind": "text", "data": {}, "position": 10_001},
        {"slot_key": "main", "kind": "text", "data": {}, "position": True},
        {"slot_key": "main", "kind": "text", "data": {}, "position": "1"},
        {"slot_key": "main", "kind": "text", "data": {}, "extra": 1},
    ]
    for data in invalid:
        with pytest.raises(ValidationError):
            ElementCreate.model_validate(data)


def test_element_update_schema() -> None:
    assert ElementUpdate().model_dump(exclude_unset=True) == {}
    update = ElementUpdate(slot_key="  aside ", data={"html": "x"}, position=3)
    assert update.slot_key == "aside"
    assert update.data == {"html": "x"}
    assert update.position == 3

    for field in ("slot_key", "data", "position"):
        with pytest.raises(ValidationError) as exc_info:
            ElementUpdate.model_validate({field: None})
        assert f"Das Feld '{field}' darf nicht null sein." in str(exc_info.value)

    for data in [
        {"slot_key": "   "},
        {"slot_key": "x" * 101},
        {"data": "nope"},
        {"position": -1},
        {"position": 10_001},
        {"position": True},
        {"bogus": 1},
    ]:
        with pytest.raises(ValidationError):
            ElementUpdate.model_validate(data)


def test_element_reorder_schema() -> None:
    payload = ElementReorder(slot_key=" main ", element_ids=[1, 2])
    assert payload.slot_key == "main"
    assert payload.element_ids == [1, 2]

    for data in [
        {"slot_key": "  ", "element_ids": [1]},
        {"slot_key": "x" * 101, "element_ids": [1]},
        {"slot_key": "main", "element_ids": [0]},
        {"slot_key": "main", "element_ids": [-1]},
        {"slot_key": "main", "element_ids": [2_147_483_648]},
        {"slot_key": "main", "element_ids": [True]},
        {"slot_key": "main", "element_ids": ["1"]},
        {"slot_key": "main", "element_ids": list(range(1, 10_002))},
        {"slot_key": "main", "element_ids": [1], "extra": 1},
    ]:
        with pytest.raises(ValidationError):
            ElementReorder.model_validate(data)


def test_element_out_schema_tolerates_legacy_data() -> None:
    now = datetime.now(timezone.utc)
    base = {
        "id": 1,
        "page_id": 2,
        "slot_key": "main",
        "position": 0,
        "kind": "text",
        "data": {"html": "<p>x</p>"},
        "created_at": now,
        "updated_at": now,
    }
    out = ElementOut.model_validate(base)
    assert out.data == {"html": "<p>x</p>"}
    assert out.kind == ElementKind.TEXT

    legacy = ElementOut.model_validate({**base, "data": "kaputt"})
    assert legacy.data == {}
    legacy_list = ElementOut.model_validate({**base, "data": [1, 2]})
    assert legacy_list.data == {}
    legacy_none = ElementOut.model_validate({**base, "data": None})
    assert legacy_none.data == {}


# --- Page schemas --------------------------------------------------------------


def test_page_create_schema_normalization_and_defaults() -> None:
    payload = PageCreate(
        title="  Startseite  ",
        slug="  Roher Slug!  ",
        layout_id=1,
        meta_title="  SEO  ",
        meta_description="  Beschreibung  ",
    )
    assert payload.title == "Startseite"
    assert payload.slug == "  Roher Slug!  "
    assert payload.status == ContentStatus.DRAFT
    assert payload.meta_title == "SEO"
    assert payload.meta_description == "Beschreibung"
    assert payload.og_image_id is None

    cleared = PageCreate(
        title="T",
        slug="s",
        layout_id=1,
        status="published",
        meta_title="   ",
        meta_description="",
        og_image_id=5,
    )
    assert cleared.status == ContentStatus.PUBLISHED
    assert cleared.meta_title is None
    assert cleared.meta_description is None
    assert cleared.og_image_id == 5

    explicit_null = PageCreate(
        title="T",
        slug="s",
        layout_id=1,
        meta_title=None,
        meta_description=None,
    )
    assert explicit_null.meta_title is None
    assert explicit_null.meta_description is None


def test_page_create_schema_rejects_invalid() -> None:
    with pytest.raises(ValidationError) as exc_info:
        PageCreate(title="   ", slug="s", layout_id=1)
    assert "Titel darf nicht leer sein." in str(exc_info.value)
    with pytest.raises(ValidationError):
        PageCreate(title="", slug="s", layout_id=1)

    for data in [
        {"title": "T", "slug": "", "layout_id": 1},
        {"title": "T", "slug": "s" * 256, "layout_id": 1},
        {"title": "T" * 256, "slug": "s", "layout_id": 1},
        {"title": "T", "slug": "s", "layout_id": 0},
        {"title": "T", "slug": "s", "layout_id": 2_147_483_648},
        {"title": "T", "slug": "s", "layout_id": True},
        {"title": "T", "slug": "s", "layout_id": "1"},
        {"title": "T", "slug": "s", "layout_id": 1, "status": "archived"},
        {"title": "T", "slug": "s", "layout_id": 1, "meta_title": "x" * 256},
        {"title": "T", "slug": "s", "layout_id": 1, "meta_description": "x" * 501},
        {"title": "T", "slug": "s", "layout_id": 1, "og_image_id": 0},
        {"title": "T", "slug": "s", "layout_id": 1, "og_image_id": True},
        {"title": "T", "slug": "s", "layout_id": 1, "extra": 1},
    ]:
        with pytest.raises(ValidationError):
            PageCreate.model_validate(data)


def test_page_update_schema() -> None:
    assert PageUpdate().model_dump(exclude_unset=True) == {}
    update = PageUpdate(
        title="  Neu  ",
        slug="neu",
        layout_id=2,
        status="published",
        meta_title="  Meta  ",
        meta_description="  ",
        og_image_id=None,
    )
    assert update.title == "Neu"
    assert update.slug == "neu"
    assert update.layout_id == 2
    assert update.status == ContentStatus.PUBLISHED
    assert update.meta_title == "Meta"
    assert update.meta_description is None
    assert update.og_image_id is None
    assert "og_image_id" in update.model_fields_set

    for field in ("title", "slug", "layout_id", "status"):
        with pytest.raises(ValidationError) as exc_info:
            PageUpdate.model_validate({field: None})
        assert f"Das Feld '{field}' darf nicht null sein." in str(exc_info.value)

    for data in [
        {"title": "   "},
        {"title": "x" * 256},
        {"slug": ""},
        {"layout_id": 0},
        {"layout_id": True},
        {"status": "nope"},
        {"meta_title": "x" * 256},
        {"meta_description": "x" * 501},
        {"og_image_id": 0},
        {"bogus": 1},
    ]:
        with pytest.raises(ValidationError):
            PageUpdate.model_validate(data)


def test_page_out_and_detail_out_schemas() -> None:
    now = datetime.now(timezone.utc)
    base = {
        "id": 1,
        "title": "Start",
        "slug": "start",
        "layout_id": 2,
        "status": "draft",
        "meta_title": None,
        "meta_description": None,
        "og_image_id": None,
        "published_at": None,
        "created_at": now,
        "updated_at": now,
    }
    page_out = PageOut.model_validate(base)
    assert page_out.status == ContentStatus.DRAFT
    assert page_out.published_at is None

    element = {
        "id": 3,
        "page_id": 1,
        "slot_key": "main",
        "position": 0,
        "kind": "text",
        "data": {"html": "<p>x</p>"},
        "created_at": now,
        "updated_at": now,
    }
    detail = PageDetailOut.model_validate({**base, "elements": [element]})
    assert len(detail.elements) == 1
    assert detail.elements[0].id == 3

    token_out = PreviewTokenOut(token="abc", expires_at=now)
    assert token_out.token == "abc"
    assert token_out.expires_at == now


# --- validate_element_data: text -----------------------------------------------


def test_validate_element_data_text(db: Session) -> None:
    data = validate_element_data(
        db,
        ElementKind.TEXT,
        {"html": '<p onclick="x()">Hi</p><script>bad()</script>'},
    )
    assert data == {"html": "<p>Hi</p>"}
    assert validate_element_data(db, ElementKind.TEXT, {"html": ""}) == {
        "html": ""
    }

    for payload in [
        "nope",
        [],
        None,
        {},
        {"html": 1},
        {"html": None},
        {"html": "<p>x</p>", "extra": 1},
    ]:
        with pytest.raises(HTTPException) as exc_info:
            validate_element_data(db, ElementKind.TEXT, payload)
        assert exc_info.value.status_code == 422
        assert _detail(exc_info)

    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(db, ElementKind.TEXT, {"html": "<p>x</p>", "x": 1})
    assert _detail(exc_info) == "Unbekanntes Feld 'x' für Element-Art 'text'."

    too_long = "a" * (MAX_ELEMENT_HTML_LENGTH + 1)
    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(db, ElementKind.TEXT, {"html": too_long})
    assert _detail(exc_info) == (
        f"Das HTML darf höchstens {MAX_ELEMENT_HTML_LENGTH} Zeichen lang sein."
    )


# --- validate_element_data: image ----------------------------------------------


def test_validate_element_data_image(db: Session) -> None:
    media = _media(db)
    data = validate_element_data(
        db,
        ElementKind.IMAGE,
        {
            "media_id": media.id,
            "alt": "  Alt  ",
            "caption": "  ",
            "link": " /kontakt ",
        },
    )
    assert data == {
        "media_id": media.id,
        "alt": "Alt",
        "caption": None,
        "link": "/kontakt",
    }
    defaults = validate_element_data(
        db, ElementKind.IMAGE, {"media_id": media.id}
    )
    assert defaults == {
        "media_id": media.id,
        "alt": None,
        "caption": None,
        "link": None,
    }

    for link in [
        "/",
        "/a/b?x=1",
        "#top",
        "https://example.com/x",
        "HTTP://EXAMPLE.COM",
        "mailto:a@b.de",
    ]:
        assert validate_element_data(
            db, ElementKind.IMAGE, {"media_id": media.id, "link": link}
        )["link"] == link

    for link in [
        "javascript:alert(1)",
        "//evil.example/x",
        "relative/path",
        "ftp://example.com",
        "http:/example.com",
        "   ",
    ]:
        if link.strip() == "":
            assert validate_element_data(
                db, ElementKind.IMAGE, {"media_id": media.id, "link": link}
            )["link"] is None
            continue
        with pytest.raises(HTTPException) as exc_info:
            validate_element_data(
                db, ElementKind.IMAGE, {"media_id": media.id, "link": link}
            )
        assert _detail(exc_info) == (
            "Der Link muss ein relativer Pfad (/…) oder eine http(s)- bzw. "
            "mailto-URL sein."
        )

    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(
            db, ElementKind.IMAGE, {"media_id": media.id, "alt": 5}
        )
    assert _detail(exc_info) == "'alt' muss ein Text sein."
    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(
            db, ElementKind.IMAGE, {"media_id": media.id, "link": 5}
        )
    assert _detail(exc_info) == "'link' muss ein Text sein."

    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(
            db,
            ElementKind.IMAGE,
            {"media_id": media.id, "alt": "x" * (MAX_IMAGE_TEXT_LENGTH + 1)},
        )
    assert _detail(exc_info) == (
        f"'alt' darf höchstens {MAX_IMAGE_TEXT_LENGTH} Zeichen lang sein."
    )
    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(
            db,
            ElementKind.IMAGE,
            {"media_id": media.id, "caption": "x" * (MAX_IMAGE_TEXT_LENGTH + 1)},
        )
    assert _detail(exc_info) == (
        f"'caption' darf höchstens {MAX_IMAGE_TEXT_LENGTH} Zeichen lang sein."
    )
    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(
            db,
            ElementKind.IMAGE,
            {"media_id": media.id, "link": "/" + "a" * MAX_IMAGE_TEXT_LENGTH},
        )
    assert _detail(exc_info) == (
        f"'link' darf höchstens {MAX_IMAGE_TEXT_LENGTH} Zeichen lang sein."
    )

    for payload in [
        {},
        {"media_id": None},
        {"media_id": True},
        {"media_id": "1"},
        {"media_id": 0},
        {"media_id": 2_147_483_648},
        {"media_id": media.id, "extra": 1},
    ]:
        with pytest.raises(HTTPException) as exc_info:
            validate_element_data(db, ElementKind.IMAGE, payload)
        assert exc_info.value.status_code == 422

    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(db, ElementKind.IMAGE, {"media_id": 9999})
    assert _detail(exc_info) == "Medium mit der ID 9999 existiert nicht."
    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(
            db, ElementKind.IMAGE, {"media_id": media.id, "x": 1}
        )
    assert _detail(exc_info) == "Unbekanntes Feld 'x' für Element-Art 'image'."


# --- validate_element_data: component ------------------------------------------


def test_validate_element_data_component(db: Session) -> None:
    component = _component(db)
    data = validate_element_data(
        db,
        ElementKind.COMPONENT,
        {
            "component_id": component.id,
            "data": {
                "heading": "  Hallo  ",
                "body": '<p onclick="x()">Text</p><script>bad()</script>',
            },
        },
    )
    assert data == {
        "component_id": component.id,
        "data": {"heading": "Hallo", "body": "<p>Text</p>"},
    }

    # Missing optional fields become null (defaults applied).
    defaults = validate_element_data(
        db,
        ElementKind.COMPONENT,
        {"component_id": component.id, "data": {"heading": "Hi"}},
    )
    assert defaults["data"] == {"heading": "Hi", "body": None}

    # Field validation errors propagate with the field key in German.
    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(
            db,
            ElementKind.COMPONENT,
            {"component_id": component.id, "data": {"heading": "Hi", "x": 1}},
        )
    assert _detail(exc_info) == "Unbekanntes Feld 'x'."
    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(
            db,
            ElementKind.COMPONENT,
            {"component_id": component.id, "data": {}},
        )
    assert _detail(exc_info) == "Feld 'heading': ist ein Pflichtfeld."
    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(
            db,
            ElementKind.COMPONENT,
            {"component_id": component.id, "data": {"heading": 5}},
        )
    assert _detail(exc_info) == "Feld 'heading': muss ein Text sein."

    for payload in [
        {},
        {"component_id": None},
        {"component_id": True},
        {"component_id": "1"},
        {"component_id": 0},
        {"component_id": component.id},
        {"component_id": component.id, "data": []},
        {"component_id": component.id, "data": None},
        {"component_id": component.id, "data": {}, "extra": 1},
    ]:
        with pytest.raises(HTTPException) as exc_info:
            validate_element_data(db, ElementKind.COMPONENT, payload)
        assert exc_info.value.status_code == 422

    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(
            db, ElementKind.COMPONENT, {"component_id": 9999, "data": {}}
        )
    assert _detail(exc_info) == "Block mit der ID 9999 existiert nicht."
    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(
            db,
            ElementKind.COMPONENT,
            {"component_id": component.id, "data": {}, "x": 1},
        )
    assert _detail(exc_info) == "Unbekanntes Feld 'x' für Element-Art 'component'."

    # Legacy/corrupt component field definitions are tolerated.
    legacy = Component(key="legacy", name="Legacy", fields="kaputt")
    db.add(legacy)
    db.commit()
    db.refresh(legacy)
    assert validate_element_data(
        db,
        ElementKind.COMPONENT,
        {"component_id": legacy.id, "data": {}},
    ) == {"component_id": legacy.id, "data": {}}


# --- validate_element_data: collection -----------------------------------------


def _collection_fields() -> list[dict]:
    return [
        _field("title", "text"),
        _field("price", "number"),
        _field("image", "media"),
        _field(
            "level",
            "select",
            options={"choices": [{"value": "beginner", "label": "Anfänger"}]},
        ),
    ]


def test_validate_element_data_collection_happy_path(db: Session) -> None:
    media = _media(db)
    collection = _collection(db, fields=_collection_fields())

    data = validate_element_data(
        db,
        ElementKind.COLLECTION,
        {
            "collection_id": collection.id,
            "limit": 5,
            "sort": "price:DESC",
            "filter": {"title": "  Kurs  ", "image": media.id, "level": "beginner"},
            "display": "  cards  ",
        },
    )
    assert data == {
        "collection_id": collection.id,
        "limit": 5,
        "sort": "price:desc",
        "filter": {"title": "Kurs", "image": media.id, "level": "beginner"},
        "display": "cards",
    }

    defaults = validate_element_data(
        db, ElementKind.COLLECTION, {"collection_id": collection.id}
    )
    assert defaults == {
        "collection_id": collection.id,
        "limit": None,
        "sort": None,
        "filter": None,
        "display": None,
    }

    # Bounds and normalization.
    assert validate_element_data(
        db,
        ElementKind.COLLECTION,
        {"collection_id": collection.id, "limit": 1, "display": "   "},
    ) == {
        "collection_id": collection.id,
        "limit": 1,
        "sort": None,
        "filter": None,
        "display": None,
    }
    assert validate_element_data(
        db,
        ElementKind.COLLECTION,
        {
            "collection_id": collection.id,
            "limit": COLLECTION_ELEMENT_MAX_LIMIT,
            "filter": {},
            "sort": "   ",
        },
    )["filter"] is None
    assert COLLECTION_ELEMENT_DEFAULT_LIMIT == 10
    assert MAX_DISPLAY_LENGTH == 100

    for fixed in ("id", "slug", "published_at", "created_at", "updated_at"):
        assert validate_element_data(
            db,
            ElementKind.COLLECTION,
            {"collection_id": collection.id, "sort": f"{fixed}:asc"},
        )["sort"] == f"{fixed}:asc"


def test_validate_element_data_collection_errors(db: Session) -> None:
    collection = _collection(db, fields=_collection_fields())
    base = {"collection_id": collection.id}

    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(db, ElementKind.COLLECTION, {"x": 1})
    assert _detail(exc_info) == (
        "Unbekanntes Feld 'x' für Element-Art 'collection'."
    )
    for payload in [
        {},
        {"collection_id": None},
        {"collection_id": True},
        {"collection_id": "1"},
        {"collection_id": 0},
        {"collection_id": 2_147_483_648},
        {**base, "extra": 1},
    ]:
        with pytest.raises(HTTPException) as exc_info:
            validate_element_data(db, ElementKind.COLLECTION, payload)
        assert exc_info.value.status_code == 422

    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(db, ElementKind.COLLECTION, {"collection_id": 9999})
    assert _detail(exc_info) == "Sammlung mit der ID 9999 existiert nicht."

    for limit in (0, -1, 51, True, "5", 1.5):
        with pytest.raises(HTTPException) as exc_info:
            validate_element_data(
                db, ElementKind.COLLECTION, {**base, "limit": limit}
            )
        assert _detail(exc_info) == "Das Limit muss zwischen 1 und 50 liegen."

    for sort in ("title", "price:", "price:up", "unknown:asc", 5):
        with pytest.raises(HTTPException) as exc_info:
            validate_element_data(
                db, ElementKind.COLLECTION, {**base, "sort": sort}
            )
        assert exc_info.value.status_code == 422
    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(
            db, ElementKind.COLLECTION, {**base, "sort": "price:up"}
        )
    assert _detail(exc_info) == "Sortierrichtung muss 'asc' oder 'desc' sein."
    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(
            db, ElementKind.COLLECTION, {**base, "sort": "unknown:asc"}
        )
    assert _detail(exc_info) == "Unbekanntes Sortierfeld 'unknown'."
    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(db, ElementKind.COLLECTION, {**base, "sort": "price"})
    assert _detail(exc_info) == (
        "Sortierung muss das Format 'feld:asc' oder 'feld:desc' haben."
    )
    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(db, ElementKind.COLLECTION, {**base, "sort": 5})
    assert _detail(exc_info) == (
        "Sortierung muss das Format 'feld:asc' oder 'feld:desc' haben."
    )

    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(db, ElementKind.COLLECTION, {**base, "filter": []})
    assert _detail(exc_info) == "Der Filter muss ein JSON-Objekt sein."
    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(
            db,
            ElementKind.COLLECTION,
            {**base, "filter": {f"k{i}": "x" for i in range(21)}},
        )
    assert _detail(exc_info) == "Der Filter darf höchstens 20 Felder enthalten."
    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(
            db, ElementKind.COLLECTION, {**base, "filter": {"nope": "x"}}
        )
    assert _detail(exc_info) == "Unbekanntes Filterfeld 'nope'."
    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(
            db, ElementKind.COLLECTION, {**base, "filter": {"title": "   "}}
        )
    assert _detail(exc_info) == "Feld 'title': darf nicht leer sein."
    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(
            db, ElementKind.COLLECTION, {**base, "filter": {"price": "x"}}
        )
    assert _detail(exc_info) == "Feld 'price': muss eine Zahl sein."
    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(
            db, ElementKind.COLLECTION, {**base, "filter": {"image": 9999}}
        )
    assert _detail(exc_info) == "Feld 'image': Medium mit der ID 9999 existiert nicht."

    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(
            db, ElementKind.COLLECTION, {**base, "display": 5}
        )
    assert _detail(exc_info) == "'display' muss ein Text sein."
    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(
            db,
            ElementKind.COLLECTION,
            {**base, "display": "x" * (MAX_DISPLAY_LENGTH + 1)},
        )
    assert _detail(exc_info) == (
        f"'display' darf höchstens {MAX_DISPLAY_LENGTH} Zeichen lang sein."
    )

    # Legacy/corrupt collection fields are tolerated.
    legacy = Collection(key="legacy", name="Legacy", fields="kaputt")
    db.add(legacy)
    db.commit()
    db.refresh(legacy)
    assert validate_element_data(
        db, ElementKind.COLLECTION, {"collection_id": legacy.id}
    ) == {
        "collection_id": legacy.id,
        "limit": None,
        "sort": None,
        "filter": None,
        "display": None,
    }
    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(
            db, ElementKind.COLLECTION, {"collection_id": legacy.id, "sort": "title:asc"}
        )
    assert _detail(exc_info) == "Unbekanntes Sortierfeld 'title'."

    # Fields with non-string keys/types are skipped.
    messy = Collection(
        key="messy",
        name="Messy",
        fields=[
            "kaputt",
            {"key": 5, "type": "text"},
            {"key": "title"},
            _field("title", "text"),
        ],
    )
    db.add(messy)
    db.commit()
    db.refresh(messy)
    assert validate_element_data(
        db, ElementKind.COLLECTION, {"collection_id": messy.id, "sort": "title:asc"}
    )["sort"] == "title:asc"


# --- validate_element_data: collection_item ------------------------------------


def test_validate_element_data_collection_item(db: Session) -> None:
    collection = _collection(db)
    other = _collection(db, key="other")
    draft_entry = _entry(db, collection, status=ContentStatus.DRAFT)
    other_entry = _entry(db, other)

    # Draft entries are allowed on write.
    data = validate_element_data(
        db,
        ElementKind.COLLECTION_ITEM,
        {"collection_id": collection.id, "entry_id": draft_entry.id},
    )
    assert data == {"collection_id": collection.id, "entry_id": draft_entry.id}

    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(
            db,
            ElementKind.COLLECTION_ITEM,
            {"collection_id": collection.id, "entry_id": other_entry.id},
        )
    assert _detail(exc_info) == (
        f"Eintrag mit der ID {other_entry.id} existiert nicht in der Sammlung "
        "'Courses'."
    )
    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(
            db,
            ElementKind.COLLECTION_ITEM,
            {"collection_id": collection.id, "entry_id": 9999},
        )
    assert _detail(exc_info) == (
        "Eintrag mit der ID 9999 existiert nicht in der Sammlung 'Courses'."
    )
    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(
            db,
            ElementKind.COLLECTION_ITEM,
            {"collection_id": 9999, "entry_id": draft_entry.id},
        )
    assert _detail(exc_info) == "Sammlung mit der ID 9999 existiert nicht."

    for payload in [
        {},
        {"collection_id": None, "entry_id": draft_entry.id},
        {"collection_id": True, "entry_id": draft_entry.id},
        {"collection_id": collection.id},
        {"collection_id": collection.id, "entry_id": None},
        {"collection_id": collection.id, "entry_id": True},
        {"collection_id": collection.id, "entry_id": "1"},
        {"collection_id": collection.id, "entry_id": 0},
        {
            "collection_id": collection.id,
            "entry_id": draft_entry.id,
            "extra": 1,
        },
    ]:
        with pytest.raises(HTTPException) as exc_info:
            validate_element_data(db, ElementKind.COLLECTION_ITEM, payload)
        assert exc_info.value.status_code == 422

    with pytest.raises(HTTPException) as exc_info:
        validate_element_data(
            db,
            ElementKind.COLLECTION_ITEM,
            {"collection_id": collection.id, "entry_id": draft_entry.id, "x": 1},
        )
    assert _detail(exc_info) == (
        "Unbekanntes Feld 'x' für Element-Art 'collection_item'."
    )


# --- Slot helpers --------------------------------------------------------------


def test_get_slot_and_legacy_slots(db: Session) -> None:
    layout = _layout(
        db,
        slots=[
            "kaputt",
            {"key": 5, "label": "X"},
            {"key": "main", "label": "Main"},
            _slot("aside"),
        ],
    )
    assert get_slot(layout, "main") == {"key": "main", "label": "Main"}
    assert get_slot(layout, "aside")["key"] == "aside"
    assert get_slot(layout, "missing") is None

    corrupt = _layout(db, slots=123, key="corrupt")
    assert get_slot(corrupt, "main") is None


def test_ensure_slot_kind(db: Session) -> None:
    layout = _layout(
        db,
        slots=[
            _slot("text_only", allowed_kinds=["text"]),
            _slot("legacy_missing"),
        ],
    )
    # Legacy slot with missing allowed_kinds allows all kinds.
    layout.slots[1].pop("allowed_kinds")
    db.commit()

    assert ensure_slot_kind(layout, "text_only", ElementKind.TEXT)["key"] == "text_only"
    assert ensure_slot_kind(layout, "legacy_missing", ElementKind.IMAGE)["key"] == "legacy_missing"

    with pytest.raises(HTTPException) as exc_info:
        ensure_slot_kind(layout, "nope", ElementKind.TEXT)
    assert _detail(exc_info) == "Bereich 'nope' existiert im Layout nicht."
    with pytest.raises(HTTPException) as exc_info:
        ensure_slot_kind(layout, "text_only", ElementKind.IMAGE)
    assert _detail(exc_info) == (
        "Element-Art 'image' ist im Bereich 'text_only' nicht erlaubt."
    )

    corrupt = _layout(
        db,
        slots=[
            {
                "key": "corrupt",
                "allowed_kinds": "text",
            },
            {
                "key": "filtered",
                "allowed_kinds": ["text", "nope", 3, None],
            },
        ],
        key="corrupt-kinds",
    )
    assert ensure_slot_kind(corrupt, "corrupt", ElementKind.COLLECTION)["key"] == "corrupt"
    assert ensure_slot_kind(corrupt, "filtered", ElementKind.TEXT)["key"] == "filtered"
    with pytest.raises(HTTPException) as exc_info:
        ensure_slot_kind(corrupt, "filtered", ElementKind.IMAGE)
    assert exc_info.value.status_code == 422


def test_ensure_component_allowed() -> None:
    slot = {"key": "main", "allowed_component_ids": [5, 7]}
    ensure_component_allowed(slot, "main", {"component_id": 5})
    with pytest.raises(HTTPException) as exc_info:
        ensure_component_allowed(slot, "main", {"component_id": 6})
    assert _detail(exc_info) == (
        "Block mit der ID 6 ist im Bereich 'main' nicht erlaubt."
    )

    # Missing or non-list whitelist allows all components.
    assert ensure_component_allowed({"key": "main"}, "main", {"component_id": 6}) is None
    assert ensure_component_allowed(
        {"key": "main", "allowed_component_ids": 5}, "main", {"component_id": 6}
    ) is None
    assert ensure_component_allowed(
        {"key": "main", "allowed_component_ids": [5]}, "main", {}
    ) is None
    assert ensure_component_allowed(
        {"key": "main", "allowed_component_ids": [5]}, "main", {"component_id": "5"}
    ) is None

    # Legacy lists ignore bools and non-int entries.
    legacy = {"key": "main", "allowed_component_ids": [True, "5", None, 5]}
    ensure_component_allowed(legacy, "main", {"component_id": 5})
    with pytest.raises(HTTPException):
        ensure_component_allowed(legacy, "main", {"component_id": 6})


def test_ensure_max_elements(db: Session) -> None:
    layout = _layout(db, slots=[_slot("main", max_elements=2)])
    page = _page(db, layout)
    other_page = _page(db, layout, slug="other")
    first = _add_element(db, page, position=0)
    _add_element(db, other_page, position=0)

    slot = get_slot(layout, "main")
    assert slot is not None
    ensure_max_elements(db, page, slot, "main")

    second = _add_element(db, page, position=1)
    with pytest.raises(HTTPException) as exc_info:
        ensure_max_elements(db, page, slot, "main")
    assert _detail(exc_info) == "Der Bereich 'main' erlaubt höchstens 2 Elemente."

    # Excluding an existing element frees one slot.
    ensure_max_elements(db, page, slot, "main", exclude_element_id=first.id)
    assert second.id != first.id

    # Unlimited or invalid limits are ignored.
    for max_value in (None, 0, -1, "3", True):
        ensure_max_elements(
            db, page, {"key": "main", "max_elements": max_value}, "main"
        )
    ensure_max_elements(db, page, {"key": "main"}, "main")


def test_validate_element_write_pipeline(db: Session) -> None:
    media = _media(db)
    component = _component(db)
    layout = _layout(
        db,
        slots=[
            _slot(
                "main",
                allowed_kinds=["text", "image", "component"],
                allowed_component_ids=[component.id],
                max_elements=2,
            ),
            _slot("limited", allowed_kinds=["text"], max_elements=1),
        ],
    )
    page = _page(db, layout)

    assert validate_element_write(
        db, page, layout, "main", ElementKind.TEXT, {"html": "<p>Hi</p>"}
    ) == {"html": "<p>Hi</p>"}
    assert validate_element_write(
        db,
        page,
        layout,
        "main",
        ElementKind.IMAGE,
        {"media_id": media.id},
    )["media_id"] == media.id
    assert validate_element_write(
        db,
        page,
        layout,
        "main",
        ElementKind.COMPONENT,
        {"component_id": component.id, "data": {"heading": "Hi"}},
    )["component_id"] == component.id

    with pytest.raises(HTTPException) as exc_info:
        validate_element_write(
            db, page, layout, "nope", ElementKind.TEXT, {"html": ""}
        )
    assert _detail(exc_info) == "Bereich 'nope' existiert im Layout nicht."

    with pytest.raises(HTTPException) as exc_info:
        validate_element_write(
            db, page, layout, "limited", ElementKind.IMAGE, {"media_id": media.id}
        )
    assert exc_info.value.status_code == 422

    with pytest.raises(HTTPException) as exc_info:
        validate_element_write(
            db, page, layout, "main", ElementKind.TEXT, {"html": 1}
        )
    assert _detail(exc_info) == "Das Feld 'html' muss ein Text sein."

    other_component = _component(db, key="other")
    with pytest.raises(HTTPException) as exc_info:
        validate_element_write(
            db,
            page,
            layout,
            "main",
            ElementKind.COMPONENT,
            {"component_id": other_component.id, "data": {"heading": "Hi"}},
        )
    assert _detail(exc_info) == (
        f"Block mit der ID {other_component.id} ist im Bereich 'main' nicht erlaubt."
    )

    # max_elements is enforced and respects exclude_element_id.
    existing = _add_element(db, page, slot_key="limited", position=0)
    with pytest.raises(HTTPException) as exc_info:
        validate_element_write(
            db, page, layout, "limited", ElementKind.TEXT, {"html": "<p>x</p>"}
        )
    assert _detail(exc_info) == "Der Bereich 'limited' erlaubt höchstens 1 Element."
    assert validate_element_write(
        db,
        page,
        layout,
        "limited",
        ElementKind.TEXT,
        {"html": "<p>y</p>"},
        exclude_element_id=existing.id,
    ) == {"html": "<p>y</p>"}


# --- check_layout_switch -------------------------------------------------------


def test_check_layout_switch_success(db: Session) -> None:
    old = _layout(db, slots=[_slot("main")])
    new = _layout(
        db,
        slots=[
            _slot("main", allowed_kinds=["text", "component"]),
            _slot("aside"),
        ],
        key="new",
    )
    page = _page(db, old)
    _add_element(db, page, slot_key="main", kind=ElementKind.TEXT)
    assert check_layout_switch(db, page, new) is None

    # Legacy new layout (missing constraints) accepts all kinds/components.
    legacy = _layout(
        db,
        slots=[{"key": "main", "label": "Main"}],
        key="legacy",
    )
    component = _component(db)
    _add_element(
        db,
        page,
        slot_key="main",
        kind=ElementKind.COMPONENT,
        data={"component_id": component.id, "data": {"heading": "Hi"}},
        position=1,
    )
    assert check_layout_switch(db, page, legacy) is None


def test_check_layout_switch_conflicts_aggregated(db: Session) -> None:
    component = _component(db)
    other = _component(db, key="other")
    old = _layout(db, slots=[_slot("main"), _slot("aside")])
    new = _layout(
        db,
        slots=[
            _slot("main", allowed_kinds=["component"], allowed_component_ids=[component.id], max_elements=1),
            _slot("text_only", allowed_kinds=["text"]),
        ],
        key="new",
    )
    page = _page(db, old)
    text = _add_element(db, page, slot_key="main", kind=ElementKind.TEXT, position=0)
    blocked_component = _add_element(
        db,
        page,
        slot_key="main",
        kind=ElementKind.COMPONENT,
        data={"component_id": other.id, "data": {}},
        position=1,
    )
    wrong_kind = _add_element(
        db, page, slot_key="text_only", kind=ElementKind.IMAGE, data={"media_id": 1}, position=0
    )
    missing_slot = _add_element(
        db, page, slot_key="aside", kind=ElementKind.TEXT, position=0
    )

    with pytest.raises(HTTPException) as exc_info:
        check_layout_switch(db, page, new)
    assert exc_info.value.status_code == 409
    detail = _detail(exc_info)
    assert detail.startswith("Das Layout kann nicht gewechselt werden: ")
    assert f"Element {text.id} (Bereich 'main', Art 'text'): Element-Art ist im Bereich nicht erlaubt." in detail
    assert f"Element {blocked_component.id} (Bereich 'main', Art 'component'): Block ist im Bereich nicht erlaubt." in detail
    assert f"Element {wrong_kind.id} (Bereich 'text_only', Art 'image'): Element-Art ist im Bereich nicht erlaubt." in detail
    assert f"Element {missing_slot.id} (Bereich 'aside', Art 'text'): Bereich existiert im neuen Layout nicht." in detail
    assert (
        "Bereich 'main': höchstens 1 Element erlaubt, aktuell 2 "
        f"(Elemente {text.id}, {blocked_component.id})."
    ) in detail
    # Element conflicts are listed before the slot-level max conflict.
    assert detail.index(f"Element {missing_slot.id}") < detail.index("Bereich 'main': höchstens")


def test_check_layout_switch_component_without_int_id_and_legacy_whitelist(
    db: Session,
) -> None:
    old = _layout(db, slots=[_slot("main")])
    new = _layout(
        db,
        slots=[
            _slot(
                "main",
                allowed_kinds=["component"],
                allowed_component_ids=[5, True, "x"],
            )
        ],
        key="new",
    )
    page = _page(db, old)
    corrupt = _add_element(
        db,
        page,
        slot_key="main",
        kind=ElementKind.COMPONENT,
        data={"component_id": "kaputt", "data": {}},
    )
    with pytest.raises(HTTPException) as exc_info:
        check_layout_switch(db, page, new)
    assert _detail(exc_info) == (
        "Das Layout kann nicht gewechselt werden: "
        f"Element {corrupt.id} (Bereich 'main', Art 'component'): "
        "Block ist im Bereich nicht erlaubt."
    )

    # A non-dict element data counts as an unknown component id.
    corrupt.data = "kaputt"
    db.commit()
    with pytest.raises(HTTPException) as exc_info:
        check_layout_switch(db, page, new)
    assert "Block ist im Bereich nicht erlaubt." in _detail(exc_info)


def test_check_layout_switch_max_elements_only_reported_once_per_slot(
    db: Session,
) -> None:
    old = _layout(db, slots=[_slot("main")])
    new = _layout(db, slots=[_slot("main", max_elements=1)], key="new")
    page = _page(db, old)
    first = _add_element(db, page, slot_key="main", position=0)
    second = _add_element(db, page, slot_key="main", position=1)
    third = _add_element(db, page, slot_key="main", position=2)

    with pytest.raises(HTTPException) as exc_info:
        check_layout_switch(db, page, new)
    detail = _detail(exc_info)
    assert detail == (
        "Das Layout kann nicht gewechselt werden: "
        "Bereich 'main': höchstens 1 Element erlaubt, aktuell 3 "
        f"(Elemente {first.id}, {second.id}, {third.id})."
    )


def test_check_layout_switch_does_not_mutate(db: Session) -> None:
    old = _layout(db, slots=[_slot("main")])
    slots_before = [_slot("main", allowed_kinds=["image"])]
    new = _layout(db, slots=slots_before, key="new")
    page = _page(db, old)
    element = _add_element(db, page, slot_key="main", kind=ElementKind.TEXT)

    with pytest.raises(HTTPException):
        check_layout_switch(db, page, new)
    db.expire_all()
    assert db.get(PageElement, element.id).kind == ElementKind.TEXT
    assert db.get(PageElement, element.id).slot_key == "main"
    assert db.get(Layout, new.id).slots[0]["allowed_kinds"] == ["image"]


# --- validate_page_for_publish ------------------------------------------------


def _publish_page_with_all_kinds(db: Session) -> tuple[Page, Layout, dict[str, PageElement]]:
    media = _media(db)
    component = _component(db)
    collection = _collection(db)
    entry = _entry(db, collection, status=ContentStatus.PUBLISHED)
    layout = _layout(db, slots=[_slot("main")])
    page = _page(db, layout)
    elements = {
        "text": _add_element(
            db, page, slot_key="main", kind=ElementKind.TEXT,
            data={"html": "<p>Hallo</p>"}, position=0,
        ),
        "image": _add_element(
            db, page, slot_key="main", kind=ElementKind.IMAGE,
            data={"media_id": media.id, "alt": None, "caption": None, "link": None},
            position=1,
        ),
        "component": _add_element(
            db, page, slot_key="main", kind=ElementKind.COMPONENT,
            data={"component_id": component.id, "data": {"heading": "Hi", "body": None}},
            position=2,
        ),
        "collection": _add_element(
            db, page, slot_key="main", kind=ElementKind.COLLECTION,
            data={"collection_id": collection.id, "limit": 5, "sort": "id:asc", "filter": None, "display": "cards"},
            position=3,
        ),
        "collection_item": _add_element(
            db, page, slot_key="main", kind=ElementKind.COLLECTION_ITEM,
            data={"collection_id": collection.id, "entry_id": entry.id},
            position=4,
        ),
    }
    return page, layout, elements


def test_validate_page_for_publish_valid_page(db: Session) -> None:
    page, layout, elements = _publish_page_with_all_kinds(db)
    assert validate_page_for_publish(db, page, layout) is None
    assert len(elements) == 5


def test_validate_page_for_publish_draft_entry_and_missing_entry(db: Session) -> None:
    collection = _collection(db)
    draft_entry = _entry(db, collection, status=ContentStatus.DRAFT)
    layout = _layout(db, slots=[_slot("main")])
    page = _page(db, layout)
    item = _add_element(
        db,
        page,
        slot_key="main",
        kind=ElementKind.COLLECTION_ITEM,
        data={"collection_id": collection.id, "entry_id": draft_entry.id},
    )

    with pytest.raises(HTTPException) as exc_info:
        validate_page_for_publish(db, page, layout)
    assert exc_info.value.status_code == 422
    detail = _detail(exc_info)
    assert detail == (
        "Die Seite kann nicht veröffentlicht werden: "
        f"Element {item.id}: Eintrag {draft_entry.id} ist nicht veröffentlicht."
    )
    assert f"Element {item.id}" in detail
    assert f"Eintrag {draft_entry.id}" in detail

    # Entry published in another collection: data validation reports the
    # membership error; the publish check itself only looks at the status.
    # Missing entry ids produce both a data error and a publish error.
    item.data = {"collection_id": collection.id, "entry_id": 9999}
    db.commit()
    with pytest.raises(HTTPException) as exc_info:
        validate_page_for_publish(db, page, layout)
    assert _detail(exc_info) == (
        "Die Seite kann nicht veröffentlicht werden: "
        f"Element {item.id}: Eintrag mit der ID 9999 existiert nicht in der "
        "Sammlung 'Courses'.; "
        f"Element {item.id}: Eintrag 9999 ist nicht veröffentlicht."
    )

    # Entry published in another collection: data validation reports the
    # membership error; the publish check itself only looks at the status.
    other = _collection(db, key="other")
    other_entry = _entry(db, other, status=ContentStatus.PUBLISHED)
    item.data = {"collection_id": collection.id, "entry_id": other_entry.id}
    db.commit()
    with pytest.raises(HTTPException) as exc_info:
        validate_page_for_publish(db, page, layout)
    assert _detail(exc_info) == (
        "Die Seite kann nicht veröffentlicht werden: "
        f"Element {item.id}: Eintrag mit der ID {other_entry.id} existiert "
        "nicht in der Sammlung 'Courses'."
    )


def test_validate_page_for_publish_legacy_invalid_data(db: Session) -> None:
    layout = _layout(db, slots=[_slot("main")])
    page = _page(db, layout)
    text = _add_element(
        db, page, slot_key="main", kind=ElementKind.TEXT, data="kaputt", position=0
    )
    collection_item = _add_element(
        db,
        page,
        slot_key="main",
        kind=ElementKind.COLLECTION_ITEM,
        data={"collection_id": "x", "entry_id": True},
        position=1,
    )
    raw_item = _add_element(
        db,
        page,
        slot_key="main",
        kind=ElementKind.COLLECTION_ITEM,
        data="kaputt",
        position=2,
    )
    with pytest.raises(HTTPException) as exc_info:
        validate_page_for_publish(db, page, layout)
    detail = _detail(exc_info)
    assert detail.startswith("Die Seite kann nicht veröffentlicht werden: ")
    assert f"Element {text.id}: Die Elementdaten müssen ein JSON-Objekt sein." in detail
    assert (
        f"Element {collection_item.id}: Das Feld 'collection_id' muss eine "
        "Sammlungs-ID (Ganzzahl) sein." in detail
    )
    assert f"Element {raw_item.id}: Die Elementdaten müssen ein JSON-Objekt sein." in detail
    # Legacy invalid data is not mutated.
    db.expire_all()
    assert db.get(PageElement, text.id).data == "kaputt"
    assert db.get(PageElement, collection_item.id).data == {
        "collection_id": "x",
        "entry_id": True,
    }


def test_validate_page_for_publish_slot_kind_whitelist_and_max_conflicts(
    db: Session,
) -> None:
    component = _component(db)
    other = _component(db, key="other")
    layout = _layout(
        db,
        slots=[
            _slot(
                "main",
                allowed_kinds=["text", "component"],
                allowed_component_ids=[component.id],
                max_elements=1,
            ),
            _slot("text_only", allowed_kinds=["text"]),
        ],
    )
    page = _page(db, layout)
    first = _add_element(db, page, slot_key="main", kind=ElementKind.TEXT, position=0)
    second = _add_element(
        db,
        page,
        slot_key="main",
        kind=ElementKind.COMPONENT,
        data={"component_id": other.id, "data": {}},
        position=1,
    )
    wrong_kind = _add_element(
        db,
        page,
        slot_key="text_only",
        kind=ElementKind.IMAGE,
        data={"media_id": 1},
        position=0,
    )
    unknown_slot = _add_element(
        db, page, slot_key="gone", kind=ElementKind.TEXT, position=0
    )

    with pytest.raises(HTTPException) as exc_info:
        validate_page_for_publish(db, page, layout)
    assert exc_info.value.status_code == 422
    detail = _detail(exc_info)
    assert detail.startswith("Die Seite kann nicht veröffentlicht werden: ")
    assert f"Element {second.id}: Block ist im Bereich nicht erlaubt." in detail
    assert f"Element {second.id}: Feld 'heading': ist ein Pflichtfeld." in detail
    assert f"Element {wrong_kind.id}: Element-Art ist im Bereich nicht erlaubt." in detail
    assert f"Element {unknown_slot.id}: Bereich existiert im Layout nicht." in detail
    assert (
        "Bereich 'main': höchstens 1 Element erlaubt, aktuell 2 "
        f"(Elemente {first.id}, {second.id})."
    ) in detail

    # A text element with valid data in main produces no error of its own.
    assert f"Element {first.id}: " not in detail


def test_validate_page_for_publish_does_not_mutate_text_html(db: Session) -> None:
    layout = _layout(db, slots=[_slot("main")])
    page = _page(db, layout)
    raw_html = '<p onclick="x()">Hi</p><script>bad()</script>'
    element = _add_element(
        db,
        page,
        slot_key="main",
        kind=ElementKind.TEXT,
        data={"html": raw_html},
    )
    assert validate_page_for_publish(db, page, layout) is None
    db.expire_all()
    assert db.get(PageElement, element.id).data == {"html": raw_html}


def test_validate_page_for_publish_empty_page(db: Session) -> None:
    layout = _layout(db, slots=[_slot("main")])
    page = _page(db, layout)
    assert validate_page_for_publish(db, page, layout) is None


# --- Position helpers ----------------------------------------------------------


def test_insert_element_append_insert_and_errors(db: Session) -> None:
    layout = _layout(db, slots=[_slot("main")])
    page = _page(db, layout)

    first = PageElement(
        page_id=page.id, slot_key="main", position=0,
        kind=ElementKind.TEXT, data={"html": "<p>1</p>"},
    )
    insert_element(db, first, None)
    assert first.position == 0

    second = PageElement(
        page_id=page.id, slot_key="main", position=0,
        kind=ElementKind.TEXT, data={"html": "<p>2</p>"},
    )
    insert_element(db, second, 0)
    db.refresh(first)
    assert first.position == 1
    assert second.position == 0

    third = PageElement(
        page_id=page.id, slot_key="main", position=0,
        kind=ElementKind.TEXT, data={"html": "<p>3</p>"},
    )
    insert_element(db, third, 1)
    db.refresh(first)
    db.refresh(second)
    assert _positions([second, third, first]) == [
        (second.id, 0),
        (third.id, 1),
        (first.id, 2),
    ]

    fourth = PageElement(
        page_id=page.id, slot_key="main", position=0,
        kind=ElementKind.TEXT, data={"html": "<p>4</p>"},
    )
    insert_element(db, fourth, 3)
    assert fourth.position == 3

    for bad in (-1, 5):
        broken = PageElement(
            page_id=page.id, slot_key="main", position=0,
            kind=ElementKind.TEXT, data={"html": ""},
        )
        with pytest.raises(HTTPException) as exc_info:
            insert_element(db, broken, bad)
        assert _detail(exc_info) == "Position muss zwischen 0 und 4 liegen."


def test_insert_element_orders_corrupt_positions(db: Session) -> None:
    layout = _layout(db, slots=[_slot("main")])
    page = _page(db, layout)
    a = _add_element(db, page, position=5)
    b = _add_element(db, page, position=5)
    c = _add_element(db, page, position=2)

    new = PageElement(
        page_id=page.id, slot_key="main", position=0,
        kind=ElementKind.TEXT, data={"html": ""},
    )
    insert_element(db, new, 0)
    db.refresh(a)
    db.refresh(b)
    db.refresh(c)
    assert [new.position, c.position, a.position, b.position] == [0, 1, 2, 3]


def test_move_element_same_slot_and_cross_slot(db: Session) -> None:
    layout = _layout(db, slots=[_slot("main"), _slot("aside")])
    page = _page(db, layout)
    a = _add_element(db, page, slot_key="main", position=0)
    b = _add_element(db, page, slot_key="main", position=1)
    c = _add_element(db, page, slot_key="main", position=2)
    x = _add_element(db, page, slot_key="aside", position=0)

    # Same-slot reorder: move a to position 2 (end).
    move_element(db, a, "main", 2)
    for element in (a, b, c):
        db.refresh(element)
    assert _positions([b, c, a]) == [(b.id, 0), (c.id, 1), (a.id, 2)]

    # Same-slot move with None appends.
    move_element(db, b, "main", None)
    for element in (a, b, c):
        db.refresh(element)
    assert _positions([c, a, b]) == [(c.id, 0), (a.id, 1), (b.id, 2)]

    # Cross-slot move to index 0: old slot renumbered, new slot shifted.
    move_element(db, a, "aside", 0)
    for element in (a, b, c, x):
        db.refresh(element)
    assert a.slot_key == "aside"
    assert _positions([a, x]) == [(a.id, 0), (x.id, 1)]
    assert _positions([c, b]) == [(c.id, 0), (b.id, 1)]

    # Cross-slot move with None appends.
    move_element(db, b, "aside", None)
    for element in (a, b, c, x):
        db.refresh(element)
    assert b.slot_key == "aside"
    assert _positions([a, x, b]) == [(a.id, 0), (x.id, 1), (b.id, 2)]
    assert c.position == 0

    # Moving to the same slot with None appends as well.
    move_element(db, a, "aside", None)
    for element in (a, b, x):
        db.refresh(element)
    assert _positions([x, b, a]) == [(x.id, 0), (b.id, 1), (a.id, 2)]


def test_move_element_out_of_range_and_corrupt_positions(db: Session) -> None:
    layout = _layout(db, slots=[_slot("main"), _slot("aside")])
    page = _page(db, layout)
    a = _add_element(db, page, slot_key="main", position=4)
    b = _add_element(db, page, slot_key="main", position=4)
    c = _add_element(db, page, slot_key="aside", position=9)

    for bad in (-1, 2):
        with pytest.raises(HTTPException) as exc_info:
            move_element(db, a, "main", bad)
        assert _detail(exc_info) == "Position muss zwischen 0 und 1 liegen."

    # Target slot is ordered by (position, id) even when positions are corrupt.
    move_element(db, a, "main", 1)
    db.refresh(a)
    db.refresh(b)
    assert a.position == 1
    assert b.position == 0

    move_element(db, c, "main", 0)
    db.refresh(a)
    db.refresh(b)
    db.refresh(c)
    assert _positions([c, b, a]) == [(c.id, 0), (b.id, 1), (a.id, 2)]


def test_delete_element_renumbers_slot(db: Session) -> None:
    layout = _layout(db, slots=[_slot("main"), _slot("aside")])
    page = _page(db, layout)
    a = _add_element(db, page, slot_key="main", position=0)
    b = _add_element(db, page, slot_key="main", position=1)
    c = _add_element(db, page, slot_key="main", position=2)
    other = _add_element(db, page, slot_key="aside", position=0)

    delete_element(db, b)
    db.refresh(a)
    db.refresh(c)
    db.refresh(other)
    assert db.get(PageElement, b.id) is None
    assert _positions([a, c]) == [(a.id, 0), (c.id, 1)]
    assert other.position == 0

    delete_element(db, a)
    delete_element(db, c)
    remaining = db.query(PageElement).filter_by(page_id=page.id, slot_key="main").all()
    assert remaining == []


def test_reorder_elements(db: Session) -> None:
    layout = _layout(db, slots=[_slot("main"), _slot("aside")])
    page = _page(db, layout)
    a = _add_element(db, page, slot_key="main", position=0)
    b = _add_element(db, page, slot_key="main", position=1)
    c = _add_element(db, page, slot_key="main", position=2)
    other = _add_element(db, page, slot_key="aside", position=0)

    ordered = reorder_elements(db, page.id, "main", [c.id, a.id, b.id])
    assert [element.id for element in ordered] == [c.id, a.id, b.id]
    assert [element.position for element in ordered] == [0, 1, 2]
    db.refresh(other)
    assert other.position == 0

    # Corrupt positions are normalized on reorder.
    a.position = 7
    db.commit()
    ordered = reorder_elements(db, page.id, "main", [b.id, c.id, a.id])
    assert [element.position for element in ordered] == [0, 1, 2]

    for ids in (
        [a.id, a.id, b.id],
        [a.id, b.id],
        [a.id, b.id, c.id, other.id],
        [],
    ):
        with pytest.raises(HTTPException) as exc_info:
            reorder_elements(db, page.id, "main", ids)
        assert _detail(exc_info) == (
            "Die Element-IDs müssen genau alle Elemente des Bereichs 'main' enthalten."
        )

    # Empty slot with empty list succeeds.
    empty_page = _page(db, layout, slug="empty")
    assert reorder_elements(db, empty_page.id, "main", []) == []
    with pytest.raises(HTTPException) as exc_info:
        reorder_elements(db, empty_page.id, "main", [a.id])
    assert exc_info.value.status_code == 422


def test_page_elements_sorted(db: Session) -> None:
    layout = _layout(
        db,
        slots=[
            "kaputt",
            {"key": 5},
            _slot("main"),
            _slot("aside"),
        ],
    )
    page = _page(db, layout)
    main_first = _add_element(db, page, slot_key="main", position=0)
    main_second = _add_element(db, page, slot_key="main", position=1)
    aside_first = _add_element(db, page, slot_key="aside", position=0)
    unknown_b = _add_element(db, page, slot_key="zzz", position=0)
    unknown_a = _add_element(db, page, slot_key="aaa", position=0)

    page.elements  # load relationship
    sorted_elements = page_elements_sorted(page, layout)
    assert [element.id for element in sorted_elements] == [
        main_first.id,
        main_second.id,
        aside_first.id,
        unknown_a.id,
        unknown_b.id,
    ]

    # Without a layout, all slots are sorted by slot key.
    sorted_without_layout = page_elements_sorted(page, None)
    assert [element.id for element in sorted_without_layout] == [
        unknown_a.id,
        aside_first.id,
        main_first.id,
        main_second.id,
        unknown_b.id,
    ]

    # Corrupt layout slots container behaves like no slots.
    corrupt = _layout(db, slots=123, key="corrupt")
    assert [element.id for element in page_elements_sorted(page, corrupt)] == [
        unknown_a.id,
        aside_first.id,
        main_first.id,
        main_second.id,
        unknown_b.id,
    ]

    # Same position in the same slot falls back to the element id.
    same_pos_1 = _add_element(db, page, slot_key="main", position=2)
    same_pos_2 = _add_element(db, page, slot_key="main", position=2)
    db.expire(page, ["elements"])
    ids = [element.id for element in page_elements_sorted(page, layout)]
    assert ids.index(same_pos_1.id) < ids.index(same_pos_2.id)

    # Transient elements without id sort first within their position.
    transient_page = Page(title="T", slug="t", layout_id=layout.id)
    transient = PageElement(
        slot_key="main", position=0, kind=ElementKind.TEXT, data={}
    )
    transient_page.elements = [transient]
    assert page_elements_sorted(transient_page, layout) == [transient]

    # Empty page.
    empty_page = Page(title="E", slug="e", layout_id=layout.id)
    empty_page.elements = []
    assert page_elements_sorted(empty_page, layout) == []
