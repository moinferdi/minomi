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
    Page,
    PageElement,
)


def _field_definitions(raw_fields: list | None) -> list[dict]:
    return [field for field in (raw_fields or []) if isinstance(field, dict)]


def media_references(db: Session, media_id: int) -> list[str]:
    """List all references blocking deletion of a media item."""
    references: list[str] = []

    pages = db.scalars(select(Page).where(Page.og_image_id == media_id)).all()
    for page in pages:
        references.append(f"Seite '{page.title}' (OG-Bild)")

    elements = db.execute(
        select(PageElement.id, Page.title)
        .join(Page, PageElement.page_id == Page.id)
        .where(PageElement.data["media_id"].as_integer() == media_id)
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
                    CollectionEntry.data[key].as_integer() == media_id,
                )
            ).all()
            for (entry_id,) in rows:
                references.append(
                    f"Eintrag {entry_id} in Sammlung '{collection.name}' (Feld '{key}')"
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
                    PageElement.data["component_id"].as_integer() == component.id,
                    PageElement.data["data"][key].as_integer() == media_id,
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
            target = (field.get("options") or {}).get("collection_id")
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
            target = (field.get("options") or {}).get("collection_id")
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
            PageElement.data["collection_id"].as_integer() == collection_id,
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
            PageElement.data["entry_id"].as_integer() == entry.id,
        )
    ).all()
    for element_id, page_title in elements:
        references.append(f"Seite '{page_title}' (Element {element_id})")

    collections = db.scalars(select(Collection)).all()
    for collection in collections:
        for field in _field_definitions(collection.fields):
            if field.get("type") != "relation":
                continue
            options = field.get("options") or {}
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
                condition = CollectionEntry.data[key].as_integer() == entry.id
            rows = db.execute(
                select(CollectionEntry.id).where(*base_conditions, condition)
            ).all()
            for (other_id,) in rows:
                references.append(
                    f"Eintrag {other_id} in Sammlung '{collection.name}' "
                    f"(Key '{collection.key}', Feld '{key}')"
                )

    # Entry referenced inside component element instances.
    components = db.scalars(select(Component)).all()
    for component in components:
        for field in _field_definitions(component.fields):
            if field.get("type") != "relation":
                continue
            options = field.get("options") or {}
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
                condition = PageElement.data["data"][key].as_integer() == entry.id
            rows = db.execute(
                select(PageElement.id, Page.title)
                .join(Page, PageElement.page_id == Page.id)
                .where(
                    PageElement.kind == ElementKind.COMPONENT,
                    PageElement.data["component_id"].as_integer() == component.id,
                    condition,
                )
            ).all()
            for element_id, page_title in rows:
                references.append(
                    f"Seite '{page_title}' (Block-Element {element_id}, "
                    f"Block '{component.name}', Feld '{key}')"
                )

    return references


def format_reference_error(subject: str, references: list[str]) -> str:
    """Build a German 409 message listing the blocking references."""
    details = ", ".join(references)
    return f"{subject} kann nicht gelöscht werden, da es noch referenziert wird: {details}."
