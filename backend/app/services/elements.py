"""Page element domain logic: data validation, slot constraints, publishing.

Elements live in layout slots with constraints (allowed kinds, component
whitelist, max elements). All checks tolerate legacy/corrupt layout slots and
field definitions and produce German error messages (422/409).
"""
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.sanitize import sanitize_html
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
from app.services.fields import (
    safe_field_definitions,
    validate_entry_data_with_fields,
    validate_field_value,
)

#: Maximum sanitized HTML length of a text element.
MAX_ELEMENT_HTML_LENGTH = 100_000
#: Maximum length of image alt/caption/link texts.
MAX_IMAGE_TEXT_LENGTH = 500
#: Maximum length of a collection element's display hint.
MAX_DISPLAY_LENGTH = 100
#: Maximum number of entries a collection element may request.
COLLECTION_ELEMENT_MAX_LIMIT = 50
#: Default number of entries a collection element requests.
COLLECTION_ELEMENT_DEFAULT_LIMIT = 10

_MAX_DB_ID = 2_147_483_647
_MAX_FILTER_KEYS = 20

_TEXT_ALLOWED_KEYS = {"html"}
_IMAGE_ALLOWED_KEYS = {"media_id", "alt", "caption", "link"}
_COMPONENT_ALLOWED_KEYS = {"component_id", "data"}
_COLLECTION_ALLOWED_KEYS = {
    "collection_id",
    "limit",
    "sort",
    "filter",
    "display",
}
_COLLECTION_ITEM_ALLOWED_KEYS = {"collection_id", "entry_id"}

_ALLOWED_KEYS: dict[ElementKind, set[str]] = {
    ElementKind.TEXT: _TEXT_ALLOWED_KEYS,
    ElementKind.IMAGE: _IMAGE_ALLOWED_KEYS,
    ElementKind.COMPONENT: _COMPONENT_ALLOWED_KEYS,
    ElementKind.COLLECTION: _COLLECTION_ALLOWED_KEYS,
    ElementKind.COLLECTION_ITEM: _COLLECTION_ITEM_ALLOWED_KEYS,
}

#: Built-in sortable columns of collection entries (same as entries endpoint).
_SORT_FIXED = {"id", "slug", "published_at", "created_at", "updated_at"}


def _error(
    message: str, status_code: int = status.HTTP_422_UNPROCESSABLE_CONTENT
) -> None:
    raise HTTPException(status_code=status_code, detail=message)


def _element_count_label(count: int) -> str:
    return "1 Element" if count == 1 else f"{count} Elemente"


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_db_id(value: Any) -> bool:
    return _is_int(value) and 1 <= value <= _MAX_DB_ID


def _check_allowed_keys(kind: ElementKind, data: dict[str, Any]) -> None:
    allowed = _ALLOWED_KEYS[kind]
    for key in data:
        if key not in allowed:
            _error(f"Unbekanntes Feld '{key}' für Element-Art '{kind.value}'.")


def _normalize_optional_text(
    value: Any, key: str, max_length: int
) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        _error(f"'{key}' muss ein Text sein.")
    stripped = value.strip()
    if not stripped:
        return None
    if len(stripped) > max_length:
        _error(f"'{key}' darf höchstens {max_length} Zeichen lang sein.")
    return stripped


def _has_unsafe_url_chars(value: str) -> bool:
    """Backslashes and ASCII control characters can alter URL parsing."""
    return any(
        char == "\\" or ord(char) < 0x20 or ord(char) == 0x7F
        for char in value
    )


def _normalize_image_link(value: Any) -> str | None:
    link = _normalize_optional_text(value, "link", MAX_IMAGE_TEXT_LENGTH)
    if link is None:
        return None
    lowered = link.lower()
    if _has_unsafe_url_chars(link):
        _error(
            "Der Link muss ein relativer Pfad (/…) oder eine http(s)- bzw. "
            "mailto-URL sein."
        )
    is_relative = link.startswith("/") and not link.startswith("//")
    is_fragment = link.startswith("#")
    is_absolute = lowered.startswith(("http://", "https://", "mailto:"))
    if not (is_relative or is_fragment or is_absolute):
        _error(
            "Der Link muss ein relativer Pfad (/…) oder eine http(s)- bzw. "
            "mailto-URL sein."
        )
    return link


#: Raw HTML accepted before sanitizing (prevents huge nh3 inputs).
MAX_ELEMENT_RAW_HTML_LENGTH = 1_000_000


def _validate_text(data: dict[str, Any]) -> dict[str, Any]:
    html = data.get("html")
    if not isinstance(html, str):
        _error("Das Feld 'html' muss ein Text sein.")
    if len(html) > MAX_ELEMENT_RAW_HTML_LENGTH:
        _error(
            f"Das HTML darf höchstens {MAX_ELEMENT_RAW_HTML_LENGTH} Zeichen "
            "lang sein."
        )
    sanitized = sanitize_html(html)
    if len(sanitized) > MAX_ELEMENT_HTML_LENGTH:
        _error(
            f"Das HTML darf höchstens {MAX_ELEMENT_HTML_LENGTH} Zeichen lang sein."
        )
    return {"html": sanitized}


def _validate_image(db: Session, data: dict[str, Any]) -> dict[str, Any]:
    media_id = data.get("media_id")
    if not _is_db_id(media_id):
        _error("Das Feld 'media_id' muss eine Medien-ID (Ganzzahl) sein.")
    if db.get(Media, media_id) is None:
        _error(f"Medium mit der ID {media_id} existiert nicht.")
    alt = _normalize_optional_text(
        data.get("alt"), "alt", MAX_IMAGE_TEXT_LENGTH
    )
    caption = _normalize_optional_text(
        data.get("caption"), "caption", MAX_IMAGE_TEXT_LENGTH
    )
    link = _normalize_image_link(data.get("link"))
    return {
        "media_id": media_id,
        "alt": alt,
        "caption": caption,
        "link": link,
    }


def _validate_component(db: Session, data: dict[str, Any]) -> dict[str, Any]:
    component_id = data.get("component_id")
    if not _is_db_id(component_id):
        _error("Das Feld 'component_id' muss eine Block-ID (Ganzzahl) sein.")
    component = db.get(Component, component_id)
    if component is None:
        _error(f"Block mit der ID {component_id} existiert nicht.")
    component_data = data.get("data")
    if not isinstance(component_data, dict):
        _error("Die Blockdaten müssen ein JSON-Objekt sein.")
    normalized = validate_entry_data_with_fields(
        db, safe_field_definitions(component.fields), component_data
    )
    return {"component_id": component_id, "data": normalized}


_VALID_FIELD_TYPES = {
    "text",
    "textarea",
    "richtext",
    "number",
    "boolean",
    "date",
    "datetime",
    "select",
    "multiselect",
    "media",
    "relation",
}


def _collection_field_map(collection: Collection) -> dict[str, dict]:
    """Map valid field keys of a collection to their definitions."""
    return {
        field["key"]: field
        for field in safe_field_definitions(collection.fields)
        if isinstance(field.get("key"), str)
        and isinstance(field.get("type"), str)
        and field.get("type") in _VALID_FIELD_TYPES
    }


def _validate_collection_sort(
    sort: Any, field_map: dict[str, dict]
) -> str | None:
    if sort is None:
        return None
    if not isinstance(sort, str):
        _error("Sortierung muss das Format 'feld:asc' oder 'feld:desc' haben.")
    sort = sort.strip()
    if not sort:
        return None
    if len(sort) > 200:
        _error("Die Sortierung ist zu lang.")
    if ":" not in sort:
        _error("Sortierung muss das Format 'feld:asc' oder 'feld:desc' haben.")
    field_key, direction = sort.split(":", 1)
    direction = direction.lower()
    if direction not in ("asc", "desc"):
        _error("Sortierrichtung muss 'asc' oder 'desc' sein.")
    if field_key not in _SORT_FIXED and field_key not in field_map:
        _error(f"Unbekanntes Sortierfeld '{field_key}'.")
    return f"{field_key}:{direction}"


def _validate_collection_filter(
    db: Session, filter_data: Any, field_map: dict[str, dict]
) -> dict[str, Any] | None:
    if filter_data is None:
        return None
    if not isinstance(filter_data, dict):
        _error("Der Filter muss ein JSON-Objekt sein.")
    if not filter_data:
        return None
    if len(filter_data) > _MAX_FILTER_KEYS:
        _error(
            f"Der Filter darf höchstens {_MAX_FILTER_KEYS} Felder enthalten."
        )
    normalized: dict[str, Any] = {}
    for key, value in filter_data.items():
        field = field_map.get(key) if isinstance(key, str) else None
        if field is None:
            _error(f"Unbekanntes Filterfeld '{key}'.")
        normalized[key] = validate_field_value(db, field, value)
    return normalized


def _validate_collection(db: Session, data: dict[str, Any]) -> dict[str, Any]:
    collection_id = data.get("collection_id")
    if not _is_db_id(collection_id):
        _error("Das Feld 'collection_id' muss eine Sammlungs-ID (Ganzzahl) sein.")
    collection = db.get(Collection, collection_id)
    if collection is None:
        _error(f"Sammlung mit der ID {collection_id} existiert nicht.")

    limit = data.get("limit")
    if limit is not None and (
        not _is_int(limit)
        or not 1 <= limit <= COLLECTION_ELEMENT_MAX_LIMIT
    ):
        _error(
            f"Das Limit muss zwischen 1 und {COLLECTION_ELEMENT_MAX_LIMIT} "
            "liegen."
        )

    field_map = _collection_field_map(collection)
    sort = _validate_collection_sort(data.get("sort"), field_map)
    filter_data = _validate_collection_filter(
        db, data.get("filter"), field_map
    )
    display = _normalize_optional_text(
        data.get("display"), "display", MAX_DISPLAY_LENGTH
    )
    return {
        "collection_id": collection_id,
        "limit": limit,
        "sort": sort,
        "filter": filter_data,
        "display": display,
    }


def _validate_collection_item(
    db: Session, data: dict[str, Any]
) -> dict[str, Any]:
    collection_id = data.get("collection_id")
    if not _is_db_id(collection_id):
        _error("Das Feld 'collection_id' muss eine Sammlungs-ID (Ganzzahl) sein.")
    collection = db.get(Collection, collection_id)
    if collection is None:
        _error(f"Sammlung mit der ID {collection_id} existiert nicht.")
    entry_id = data.get("entry_id")
    if not _is_db_id(entry_id):
        _error("Das Feld 'entry_id' muss eine Eintrags-ID (Ganzzahl) sein.")
    entry = db.get(CollectionEntry, entry_id)
    if entry is None or entry.collection_id != collection_id:
        _error(
            f"Eintrag mit der ID {entry_id} existiert nicht in der Sammlung "
            f"'{collection.name}'."
        )
    return {"collection_id": collection_id, "entry_id": entry_id}


def validate_element_data(
    db: Session, kind: ElementKind, data: Any
) -> dict[str, Any]:
    """Validate and normalize element data for the given kind (422 on error)."""
    if not isinstance(data, dict):
        _error("Die Elementdaten müssen ein JSON-Objekt sein.")
    _check_allowed_keys(kind, data)
    if kind == ElementKind.TEXT:
        return _validate_text(data)
    if kind == ElementKind.IMAGE:
        return _validate_image(db, data)
    if kind == ElementKind.COMPONENT:
        return _validate_component(db, data)
    if kind == ElementKind.COLLECTION:
        return _validate_collection(db, data)
    return _validate_collection_item(db, data)


# --- Slot constraints ---------------------------------------------------------


def _slot_entries(layout: Layout) -> list[dict]:
    """Return usable slot dicts of a layout (legacy/corrupt tolerant)."""
    raw_slots = layout.slots if isinstance(layout.slots, list) else []
    return [
        slot
        for slot in raw_slots
        if isinstance(slot, dict) and isinstance(slot.get("key"), str)
    ]


def _allowed_kinds(slot: dict) -> set[str]:
    """Allowed kind values of a slot; missing/invalid => all kinds allowed."""
    raw_kinds = slot.get("allowed_kinds")
    if not isinstance(raw_kinds, list):
        return {kind.value for kind in ElementKind}
    return {
        kind
        for kind in raw_kinds
        if isinstance(kind, str) and kind in ElementKind._value2member_map_
    }


def _allowed_component_ids(slot: dict) -> list[int] | None:
    """Component whitelist of a slot; missing/empty/invalid => None (all)."""
    raw_ids = slot.get("allowed_component_ids")
    if not isinstance(raw_ids, list):
        return None
    valid = [item for item in raw_ids if _is_db_id(item)]
    return valid or None


def _max_elements(slot: dict) -> int | None:
    value = slot.get("max_elements")
    if not _is_int(value) or value < 1:
        return None
    return value


def get_slot(layout: Layout, slot_key: str) -> dict | None:
    """Return the slot definition with ``slot_key`` or ``None``."""
    for slot in _slot_entries(layout):
        if slot["key"] == slot_key:
            return slot
    return None


def ensure_slot_kind(layout: Layout, slot_key: str, kind: ElementKind) -> dict:
    """Ensure the slot exists in the layout and allows the element kind."""
    slot = get_slot(layout, slot_key)
    if slot is None:
        _error(f"Bereich '{slot_key}' existiert im Layout nicht.")
    if kind.value not in _allowed_kinds(slot):
        _error(
            f"Element-Art '{kind.value}' ist im Bereich '{slot_key}' nicht erlaubt."
        )
    return slot


def ensure_component_allowed(
    slot: dict, slot_key: str, data: dict[str, Any]
) -> None:
    """Ensure the component id in element data is in the slot whitelist."""
    component_id = data.get("component_id")
    if not _is_int(component_id):
        return
    allowed = _allowed_component_ids(slot)
    if allowed is not None and component_id not in allowed:
        _error(
            f"Block mit der ID {component_id} ist im Bereich '{slot_key}' nicht "
            "erlaubt."
        )


def _count_slot_elements(
    db: Session,
    page_id: int,
    slot_key: str,
    *,
    exclude_element_id: int | None = None,
) -> int:
    from sqlalchemy import func

    stmt = select(func.count(PageElement.id)).where(
        PageElement.page_id == page_id,
        PageElement.slot_key == slot_key,
    )
    if exclude_element_id is not None:
        stmt = stmt.where(PageElement.id != exclude_element_id)
    return db.scalar(stmt) or 0


def ensure_max_elements(
    db: Session,
    page: Page,
    slot: dict,
    slot_key: str,
    *,
    exclude_element_id: int | None = None,
) -> None:
    """Ensure adding an element stays within the slot's max_elements limit."""
    max_elements = _max_elements(slot)
    if max_elements is None:
        return
    count = _count_slot_elements(
        db, page.id, slot_key, exclude_element_id=exclude_element_id
    )
    if count >= max_elements:
        _error(
            f"Der Bereich '{slot_key}' erlaubt höchstens "
            f"{_element_count_label(max_elements)}."
        )


def validate_element_write(
    db: Session,
    page: Page,
    layout: Layout,
    slot_key: str,
    kind: ElementKind,
    data: Any,
    *,
    exclude_element_id: int | None = None,
) -> dict[str, Any]:
    """Validate an element write: slot, data, whitelist and max_elements."""
    slot = ensure_slot_kind(layout, slot_key, kind)
    normalized = validate_element_data(db, kind, data)
    if kind == ElementKind.COMPONENT:
        ensure_component_allowed(slot, slot_key, normalized)
    ensure_max_elements(
        db, page, slot, slot_key, exclude_element_id=exclude_element_id
    )
    return normalized


def _element_component_id(element: PageElement) -> int | None:
    data = element.data if isinstance(element.data, dict) else {}
    value = data.get("component_id")
    return value if _is_int(value) else None


def _slot_conflict_reason(
    slot: dict | None, element: PageElement, *, layout_label: str = "neuen Layout"
) -> str | None:
    """Return why an element does not fit a slot (or ``None`` if it fits)."""
    if slot is None:
        return f"Bereich existiert im {layout_label} nicht."
    if element.kind.value not in _allowed_kinds(slot):
        return "Element-Art ist im Bereich nicht erlaubt."
    if element.kind == ElementKind.COMPONENT:
        allowed = _allowed_component_ids(slot)
        if allowed is not None and _element_component_id(element) not in allowed:
            return "Block ist im Bereich nicht erlaubt."
    return None


def _page_elements(db: Session, page: Page) -> list[PageElement]:
    return list(
        db.scalars(
            select(PageElement)
            .where(PageElement.page_id == page.id)
            .order_by(PageElement.position, PageElement.id)
        )
    )


def _max_elements_conflicts(
    elements: list[PageElement], layout: Layout
) -> list[tuple[str, int, int, list[int]]]:
    """Return ``(slot_key, max, count, element_ids)`` for overfull slots."""
    by_slot: dict[str, list[PageElement]] = {}
    for element in elements:
        by_slot.setdefault(element.slot_key, []).append(element)
    conflicts: list[tuple[str, int, int, list[int]]] = []
    for slot_key, slot_elements in by_slot.items():
        slot = get_slot(layout, slot_key)
        if slot is None:
            continue
        max_elements = _max_elements(slot)
        if max_elements is not None and len(slot_elements) > max_elements:
            conflicts.append(
                (
                    slot_key,
                    max_elements,
                    len(slot_elements),
                    [element.id for element in slot_elements],
                )
            )
    return conflicts


def check_layout_switch(db: Session, page: Page, new_layout: Layout) -> None:
    """Ensure all elements of a page fit the new layout; raises 409 on conflict."""
    elements = _page_elements(db, page)
    messages: list[str] = []
    for element in elements:
        slot = get_slot(new_layout, element.slot_key)
        reason = _slot_conflict_reason(slot, element)
        if reason is not None:
            messages.append(
                f"Element {element.id} (Bereich '{element.slot_key}', Art "
                f"'{element.kind.value}'): {reason}"
            )
    for slot_key, max_elements, count, ids in _max_elements_conflicts(
        elements, new_layout
    ):
        id_list = ", ".join(str(element_id) for element_id in ids)
        messages.append(
            f"Bereich '{slot_key}': höchstens "
            f"{_element_count_label(max_elements)} erlaubt, aktuell {count} "
            f"(Elemente {id_list})."
        )
    if messages:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Das Layout kann nicht gewechselt werden: "
            + "; ".join(messages),
        )


def validate_page_for_publish(
    db: Session, page: Page, layout: Layout
) -> None:
    """Validate all elements of a page before publishing; raises 422 on error."""
    elements = _page_elements(db, page)
    errors: list[str] = []
    for element in elements:
        slot = get_slot(layout, element.slot_key)
        reason = _slot_conflict_reason(slot, element, layout_label="Layout")
        if reason is not None:
            errors.append(f"Element {element.id}: {reason}")
        try:
            validate_element_data(db, element.kind, element.data)
        except HTTPException as exc:
            errors.append(f"Element {element.id}: {exc.detail}")

    for slot_key, max_elements, count, ids in _max_elements_conflicts(
        elements, layout
    ):
        id_list = ", ".join(str(element_id) for element_id in ids)
        errors.append(
            f"Bereich '{slot_key}': höchstens "
            f"{_element_count_label(max_elements)} erlaubt, aktuell {count} "
            f"(Elemente {id_list})."
        )

    # Collection item elements must reference existing published entries.
    item_elements = [
        element
        for element in elements
        if element.kind == ElementKind.COLLECTION_ITEM
    ]
    entry_ids_set: set[int] = set()
    for element in item_elements:
        if not isinstance(element.data, dict):
            continue
        candidate = element.data.get("entry_id")
        if _is_db_id(candidate):
            entry_ids_set.add(candidate)
    entry_ids = sorted(entry_ids_set)
    entries: dict[int, CollectionEntry] = {}
    if entry_ids:
        entries = {
            entry.id: entry
            for entry in db.scalars(
                select(CollectionEntry).where(CollectionEntry.id.in_(entry_ids))
            )
        }
    for element in item_elements:
        data = element.data if isinstance(element.data, dict) else {}
        entry_id = data.get("entry_id")
        if not _is_db_id(entry_id):
            continue
        entry = entries.get(entry_id)
        if entry is None or entry.status != ContentStatus.PUBLISHED:
            errors.append(
                f"Element {element.id}: Eintrag {entry_id} ist nicht "
                "veröffentlicht."
            )

    if errors:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Die Seite kann nicht veröffentlicht werden: "
            + "; ".join(errors),
        )


# --- Position helpers ---------------------------------------------------------


def _slot_elements(
    db: Session,
    page_id: int,
    slot_key: str,
    *,
    exclude_element_id: int | None = None,
) -> list[PageElement]:
    elements = list(
        db.scalars(
            select(PageElement)
            .where(
                PageElement.page_id == page_id,
                PageElement.slot_key == slot_key,
            )
            .order_by(PageElement.position, PageElement.id)
        )
    )
    return [
        element
        for element in elements
        if element.id is None or element.id != exclude_element_id
    ]


def _assign_positions(db: Session, elements: list[PageElement]) -> None:
    for index, element in enumerate(elements):
        element.position = index
    db.flush()


def insert_element(
    db: Session, element: PageElement, position: int | None
) -> None:
    """Insert a new element into its slot at ``position`` and renumber."""
    existing = _slot_elements(db, element.page_id, element.slot_key)
    if position is None:
        index = len(existing)
    else:
        if not 0 <= position <= len(existing):
            _error(f"Position muss zwischen 0 und {len(existing)} liegen.")
        index = position
    element.position = index
    db.add(element)
    db.flush()
    order = existing[:index] + [element] + existing[index:]
    _assign_positions(db, order)


def move_element(
    db: Session,
    element: PageElement,
    new_slot_key: str,
    new_position: int | None,
) -> None:
    """Move an element to another slot and/or position and renumber."""
    old_slot_key = element.slot_key
    target = _slot_elements(
        db, element.page_id, new_slot_key, exclude_element_id=element.id
    )
    if new_position is None:
        index = len(target)
    else:
        if not 0 <= new_position <= len(target):
            _error(f"Position muss zwischen 0 und {len(target)} liegen.")
        index = new_position
    if new_slot_key != old_slot_key:
        remaining = _slot_elements(
            db, element.page_id, old_slot_key, exclude_element_id=element.id
        )
        _assign_positions(db, remaining)
        element.slot_key = new_slot_key
    order = target[:index] + [element] + target[index:]
    _assign_positions(db, order)


def delete_element(db: Session, element: PageElement) -> None:
    """Delete an element and renumber the remaining elements of its slot."""
    page_id = element.page_id
    slot_key = element.slot_key
    db.delete(element)
    db.flush()
    remaining = _slot_elements(db, page_id, slot_key)
    _assign_positions(db, remaining)


def reorder_elements(
    db: Session, page_id: int, slot_key: str, element_ids: list[int]
) -> list[PageElement]:
    """Set the order of all elements in a slot; returns the elements in order."""
    elements = _slot_elements(db, page_id, slot_key)
    by_id = {element.id: element for element in elements}
    if len(element_ids) != len(set(element_ids)) or set(element_ids) != set(
        by_id
    ):
        _error(
            "Die Element-IDs müssen genau alle Elemente des Bereichs "
            f"'{slot_key}' enthalten."
        )
    ordered = [by_id[element_id] for element_id in element_ids]
    _assign_positions(db, ordered)
    return ordered


def page_elements_sorted(
    page: Page, layout: Layout | None
) -> list[PageElement]:
    """Return the page's elements sorted by layout slot order, then position."""
    slot_order: dict[str, int] = {}
    if layout is not None:
        for index, slot in enumerate(_slot_entries(layout)):
            slot_order.setdefault(slot["key"], index)
    unknown_order = len(slot_order)

    def sort_key(element: PageElement) -> tuple[int, str, int, int]:
        order = slot_order.get(element.slot_key, unknown_order)
        return (order, element.slot_key, element.position, element.id or 0)

    return sorted(page.elements or [], key=sort_key)
