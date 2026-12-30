"""Reference lookups and delete guards (PostgreSQL JSONB queries).

All checks live here so that delete endpoints can report blocking references
in German error messages (409).
"""
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.enums import ElementKind
from app.models import (
    Collection,
    CollectionEntry,
    Component,
    Layout,
    Page,
    PageElement,
)
from app.services.fields import field_options, safe_field_definitions


def _field_definitions(raw_fields: object) -> list[dict]:
    """Return stored field definitions as dicts with a string key."""
    return [
        field
        for field in safe_field_definitions(raw_fields)
        if isinstance(field.get("key"), str)
    ]


def _options(field: dict) -> dict:
    return field_options(field)


def _collection_elements(db: Session, collection_id: int) -> list[tuple[PageElement, str]]:
    """Return collection list elements referencing ``collection_id``."""
    rows = db.execute(
        select(PageElement, Page.title)
        .join(Page, PageElement.page_id == Page.id)
        .where(
            PageElement.kind == ElementKind.COLLECTION,
            PageElement.data["collection_id"].as_string() == str(collection_id),
        )
        .order_by(PageElement.id)
    ).all()
    return [(element, title) for element, title in rows]


def _filter_contains_media(element: PageElement, key: str, media_id: int) -> bool:
    data = element.data if isinstance(element.data, dict) else {}
    filter_data = data.get("filter")
    if not isinstance(filter_data, dict):
        return False
    value = filter_data.get(key)
    return value == media_id and not isinstance(value, bool)


def _filter_contains_entry(element: PageElement, key: str, entry_id: int) -> bool:
    data = element.data if isinstance(element.data, dict) else {}
    filter_data = data.get("filter")
    if not isinstance(filter_data, dict):
        return False
    value = filter_data.get(key)
    if isinstance(value, list):
        return any(
            isinstance(item, int) and not isinstance(item, bool) and item == entry_id
            for item in value
        )
    return isinstance(value, int) and not isinstance(value, bool) and value == entry_id


def media_references(db: Session, media_id: int) -> list[str]:
    """List all references blocking deletion of a media item."""
    references: list[str] = []

    pages = db.scalars(select(Page).where(Page.og_image_id == media_id)).all()
    for page in pages:
        references.append(f"Seite '{page.title}' (OG-Bild)")

    elements = db.execute(
        select(PageElement.id, Page.title)
        .join(Page, PageElement.page_id == Page.id)
        .where(PageElement.data["media_id"].as_string() == str(media_id))
    ).all()
    for element_id, page_title in elements:
        references.append(f"Seite '{page_title}' (Element {element_id})")

    collections = db.scalars(select(Collection)).all()
    for collection in collections:
        for field in _field_definitions(collection.fields):
            if field.get("type") != "media" or not field.get("key"):
                continue
            key = field["key"]
            if field.get("default") == media_id:
                references.append(
                    f"Sammlung '{collection.name}' (Standardwert Feld '{key}')"
                )
            rows = db.execute(
                select(CollectionEntry.id)
                .where(
                    CollectionEntry.collection_id == collection.id,
                    CollectionEntry.data[key].as_string() == str(media_id),
                )
            ).all()
            for (entry_id,) in rows:
                references.append(
                    f"Eintrag {entry_id} in Sammlung '{collection.name}' (Feld '{key}')"
                )
        for element, page_title in _collection_elements(db, collection.id):
            for field in _field_definitions(collection.fields):
                if field.get("type") != "media" or not field.get("key"):
                    continue
                if _filter_contains_media(element, field["key"], media_id):
                    references.append(
                        f"Seite '{page_title}' (Sammlungs-Element {element.id}, "
                        f"Filter '{field['key']}')"
                    )

    # Media referenced inside component element instances
    # (page_elements.data = {"component_id": ..., "data": {...}}).
    components = db.scalars(select(Component)).all()
    for component in components:
        for field in _field_definitions(component.fields):
            if field.get("type") != "media" or not field.get("key"):
                continue
            key = field["key"]
            if field.get("default") == media_id:
                references.append(
                    f"Block '{component.name}' (Standardwert Feld '{key}')"
                )
            rows = db.execute(
                select(PageElement.id, Page.title)
                .join(Page, PageElement.page_id == Page.id)
                .where(
                    PageElement.kind == ElementKind.COMPONENT,
                    PageElement.data["component_id"].as_string() == str(component.id),
                    PageElement.data["data"][key].as_string() == str(media_id),
                )
            ).all()
            for element_id, page_title in rows:
                references.append(
                    f"Seite '{page_title}' (Block-Element {element_id}, Feld '{key}')"
                )

    return references


def collection_references(db: Session, collection_id: int) -> list[str]:
    """List all references blocking deletion of a collection."""
    references: list[str] = []

    collections = db.scalars(select(Collection)).all()
    for collection in collections:
        for field in _field_definitions(collection.fields):
            if field.get("type") != "relation":
                continue
            target = _options(field).get("collection_id")
            if target == collection_id:
                references.append(
                    f"Sammlung '{collection.name}' (Key '{collection.key}', "
                    f"Feld '{field.get('key')}')"
                )

    components = db.scalars(select(Component)).all()
    for component in components:
        for field in _field_definitions(component.fields):
            if field.get("type") != "relation":
                continue
            target = _options(field).get("collection_id")
            if target == collection_id:
                references.append(
                    f"Block '{component.name}' (Feld '{field.get('key')}')"
                )

    elements = db.execute(
        select(PageElement.id, Page.title)
        .join(Page, PageElement.page_id == Page.id)
        .where(
            PageElement.kind.in_(
                [ElementKind.COLLECTION, ElementKind.COLLECTION_ITEM]
            ),
            PageElement.data["collection_id"].as_string() == str(collection_id),
        )
    ).all()
    for element_id, page_title in elements:
        references.append(f"Seite '{page_title}' (Element {element_id})")

    return references


def entry_references(db: Session, entry: CollectionEntry) -> list[str]:
    """List all references blocking deletion of a collection entry."""
    references: list[str] = []

    elements = db.execute(
        select(PageElement.id, Page.title)
        .join(Page, PageElement.page_id == Page.id)
        .where(
            PageElement.kind == ElementKind.COLLECTION_ITEM,
            PageElement.data["entry_id"].as_string() == str(entry.id),
        )
    ).all()
    for element_id, page_title in elements:
        references.append(f"Seite '{page_title}' (Element {element_id})")

    collections = db.scalars(select(Collection)).all()
    for collection in collections:
        for field in _field_definitions(collection.fields):
            if field.get("type") != "relation":
                continue
            options = _options(field)
            if options.get("collection_id") != entry.collection_id:
                continue
            key = field["key"]
            if field.get("default") == entry.id or (
                options.get("multiple")
                and isinstance(field.get("default"), list)
                and entry.id in field["default"]
            ):
                references.append(
                    f"Sammlung '{collection.name}' (Standardwert Feld '{key}')"
                )
            base_conditions = [
                CollectionEntry.collection_id == collection.id,
                CollectionEntry.id != entry.id,
            ]
            if options.get("multiple"):
                condition = CollectionEntry.data[key].op("@>")(
                    func.jsonb_build_array(entry.id)
                )
            else:
                condition = CollectionEntry.data[key].as_string() == str(entry.id)
            rows = db.execute(
                select(CollectionEntry.id).where(*base_conditions, condition)
            ).all()
            for (other_id,) in rows:
                references.append(
                    f"Eintrag {other_id} in Sammlung '{collection.name}' "
                    f"(Key '{collection.key}', Feld '{key}')"
                )
        for element, page_title in _collection_elements(db, collection.id):
            for field in _field_definitions(collection.fields):
                if field.get("type") != "relation":
                    continue
                options = _options(field)
                if options.get("collection_id") != entry.collection_id:
                    continue
                key = field.get("key")
                if isinstance(key, str) and _filter_contains_entry(
                    element, key, entry.id
                ):
                    references.append(
                        f"Seite '{page_title}' (Sammlungs-Element {element.id}, "
                        f"Filter '{key}')"
                    )

    # Entry referenced inside component element instances.
    components = db.scalars(select(Component)).all()
    for component in components:
        for field in _field_definitions(component.fields):
            if field.get("type") != "relation":
                continue
            options = _options(field)
            if options.get("collection_id") != entry.collection_id:
                continue
            key = field["key"]
            if field.get("default") == entry.id or (
                options.get("multiple")
                and isinstance(field.get("default"), list)
                and entry.id in field["default"]
            ):
                references.append(
                    f"Block '{component.name}' (Standardwert Feld '{key}')"
                )
            if options.get("multiple"):
                condition = PageElement.data["data"][key].op("@>")(
                    func.jsonb_build_array(entry.id)
                )
            else:
                condition = PageElement.data["data"][key].as_string() == str(entry.id)
            rows = db.execute(
                select(PageElement.id, Page.title)
                .join(Page, PageElement.page_id == Page.id)
                .where(
                    PageElement.kind == ElementKind.COMPONENT,
                    PageElement.data["component_id"].as_string() == str(component.id),
                    condition,
                )
            ).all()
            for element_id, page_title in rows:
                references.append(
                    f"Seite '{page_title}' (Block-Element {element_id}, "
                    f"Block '{component.name}', Feld '{key}')"
                )

    return references


def component_references(db: Session, component_id: int) -> list[str]:
    """List all references blocking deletion of a component."""
    references: list[str] = []

    elements = db.execute(
        select(PageElement.id, Page.title)
        .join(Page, PageElement.page_id == Page.id)
        .where(
            PageElement.kind == ElementKind.COMPONENT,
            PageElement.data["component_id"].as_string() == str(component_id),
        )
        .order_by(PageElement.id)
    ).all()
    for element_id, page_title in elements:
        references.append(f"Seite '{page_title}' (Block-Element {element_id})")

    layouts = db.scalars(select(Layout).order_by(Layout.id)).all()
    for layout in layouts:
        slots = layout.slots if isinstance(layout.slots, list) else []
        for slot in slots:
            if not isinstance(slot, dict):
                continue
            allowed = slot.get("allowed_component_ids")
            if isinstance(allowed, list) and any(
                isinstance(item, int)
                and not isinstance(item, bool)
                and item == component_id
                for item in allowed
            ):
                references.append(
                    f"Layout '{layout.name}' (Bereich '{slot.get('key')}')"
                )

    return references


def layout_references(db: Session, layout_id: int) -> list[str]:
    """List all references blocking deletion of a layout."""
    pages = db.scalars(
        select(Page).where(Page.layout_id == layout_id).order_by(Page.id)
    ).all()
    return [f"Seite '{page.title}' (ID {page.id})" for page in pages]


def format_reference_error(subject: str, references: list[str]) -> str:
    """Build a German 409 message listing the blocking references.

    The wording avoids gendered pronouns because subjects differ ("Das Layout",
    "Der Block", "Der Eintrag", "Das Medium", "Die Sammlung").
    """
    details = ", ".join(references)
    return f"{subject} kann nicht gelöscht werden, da noch Referenzen existieren: {details}."
