"""Safe schema evolution rules for collections and components (409 instead of data loss)."""
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.enums import ElementKind
from app.models import Collection, CollectionEntry, Component, PageElement
from app.services.fields import (
    safe_field_definitions,
    validate_entry_data_with_fields,
    validate_field_value,
    validate_title_slug_fields,
)


def _conflict(message: str) -> None:
    raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=message)


def _has_value(value: Any) -> bool:
    return not _is_empty(value)


def _is_empty(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip() == ""
    if isinstance(value, list):
        return len(value) == 0
    return False


def _dative_plural(label: str) -> str:
    """German dative plural for messages like "wird noch von Einträgen verwendet"."""
    if label.endswith(("n", "s")):
        return label
    return f"{label}n"


def _check_field_evolution(
    db: Session,
    old_fields: list[dict],
    new_fields: list[dict],
    stored_data: list[dict[str, Any]],
    entity_label: str,
) -> tuple[list[str], list[dict[str, Any]]]:
    """Apply the shared safe field-evolution rules to stored data dicts.

    Returns the removed field keys and the filtered data dicts (removed all-null
    keys stripped). Raises 409 on any unsafe change.
    """
    old_by_key = {
        field["key"]: field
        for field in safe_field_definitions(old_fields)
        if isinstance(field.get("key"), str)
    }
    new_by_key = {
        field["key"]: field
        for field in safe_field_definitions(new_fields)
        if isinstance(field.get("key"), str)
    }
    dative_label = _dative_plural(entity_label)

    removed_keys: list[str] = []
    for key in old_by_key:
        if key not in new_by_key:
            if any(_has_value(data.get(key)) for data in stored_data):
                _conflict(
                    f"Das Feld '{key}' kann nicht entfernt werden, da {entity_label} "
                    "einen Wert dafür gespeichert haben."
                )
            removed_keys.append(key)

    for key, old_field in old_by_key.items():
        new_field = new_by_key.get(key)
        if new_field is None:
            continue
        if old_field.get("type") != new_field.get("type"):
            if any(_has_value(data.get(key)) for data in stored_data):
                _conflict(
                    f"Der Typ des Feldes '{key}' kann nicht geändert werden, "
                    f"da {entity_label} einen Wert dafür gespeichert haben."
                )

    for key, old_field in old_by_key.items():
        new_field = new_by_key.get(key)
        if new_field is None:
            continue
        if old_field.get("type") not in ("select", "multiselect"):
            continue
        if new_field.get("type") != old_field.get("type"):
            continue
        old_options = old_field.get("options")
        new_options = new_field.get("options")
        old_choices = (
            old_options.get("choices", []) if isinstance(old_options, dict) else []
        )
        new_choices = (
            new_options.get("choices", []) if isinstance(new_options, dict) else []
        )
        old_values = {
            choice["value"]
            for choice in old_choices
            if isinstance(choice, dict) and isinstance(choice.get("value"), str)
        }
        new_values = {
            choice["value"]
            for choice in new_choices
            if isinstance(choice, dict) and isinstance(choice.get("value"), str)
        }
        removed_choices = sorted(old_values - new_values)
        for value in removed_choices:
            used = False
            for data in stored_data:
                stored = data.get(key)
                if old_field.get("type") == "select" and stored == value:
                    used = True
                    break
                if (
                    old_field.get("type") == "multiselect"
                    and isinstance(stored, list)
                    and value in stored
                ):
                    used = True
                    break
            if used:
                _conflict(
                    f"Die Auswahl '{value}' im Feld '{key}' wird noch von "
                    f"{dative_label} verwendet und kann nicht entfernt werden."
                )

    for key, new_field in new_by_key.items():
        if key in old_by_key:
            continue
        if new_field.get("required") and stored_data:
            _conflict(
                f"Das neue Pflichtfeld '{key}' kann nicht angelegt werden, da "
                f"bereits {entity_label} existieren."
            )

    for key, old_field in old_by_key.items():
        new_field = new_by_key.get(key)
        if new_field is None:
            continue
        if new_field.get("required") and not old_field.get("required"):
            for data in stored_data:
                if _is_empty(data.get(key)):
                    _conflict(
                        f"Das Feld '{key}' kann nicht zum Pflichtfeld werden, "
                        f"da nicht alle {entity_label} einen Wert besitzen."
                    )

    # Validate all existing data against the resulting schema (covers
    # max_length shrinking, min/max changes, removed choices, ...).
    filtered_data: list[dict[str, Any]] = []
    for data in stored_data:
        filtered = {
            key: value for key, value in data.items() if key not in removed_keys
        }
        try:
            validate_entry_data_with_fields(db, new_fields, filtered)
        except HTTPException as exc:
            _conflict(f"Die Schemaänderung ist nicht möglich: {exc.detail}")
        filtered_data.append(filtered)

    return removed_keys, filtered_data


_FIXED_SORT_KEYS = {"id", "slug", "published_at", "created_at", "updated_at"}


def _check_collection_element_references(
    db: Session, collection: Collection, new_fields: list[dict]
) -> None:
    """Ensure filter/sort hints of collection elements stay valid.

    Removing/retyping a field (or removing a choice) used by a collection
    element's ``filter``/``sort`` would leave published pages with stale
    references, so it is rejected with 409. Corrupt legacy filter keys that
    never existed in the schema are ignored.
    """
    from app.models import Page, PageElement

    old_by_key = {
        field["key"]: field
        for field in safe_field_definitions(collection.fields)
        if isinstance(field.get("key"), str)
    }
    new_by_key = {
        field["key"]: field
        for field in safe_field_definitions(new_fields)
        if isinstance(field.get("key"), str)
    }
    rows = db.execute(
        select(PageElement, Page.title)
        .join(Page, PageElement.page_id == Page.id)
        .where(
            PageElement.kind == ElementKind.COLLECTION,
            PageElement.data["collection_id"].as_string() == str(collection.id),
        )
        .order_by(PageElement.id)
    ).all()
    for element, page_title in rows:
        data = element.data if isinstance(element.data, dict) else {}
        sort = data.get("sort")
        if isinstance(sort, str) and ":" in sort:
            field_key = sort.split(":", 1)[0]
            if field_key in _FIXED_SORT_KEYS:
                pass
            elif field_key not in new_by_key:
                if field_key in old_by_key:
                    _conflict(
                        f"Das Feld '{field_key}' kann nicht entfernt werden, da "
                        f"Seite '{page_title}' (Element {element.id}) danach "
                        "sortiert."
                    )
            else:
                old_field = old_by_key.get(field_key)
                if old_field is not None and old_field.get("type") != new_by_key[
                    field_key
                ].get("type"):
                    _conflict(
                        f"Der Typ des Feldes '{field_key}' kann nicht geändert "
                        f"werden, da Seite '{page_title}' (Element "
                        f"{element.id}) danach sortiert."
                    )
        filter_data = data.get("filter")
        if isinstance(filter_data, dict):
            for key, value in filter_data.items():
                if key not in old_by_key and key not in new_by_key:
                    # Corrupt legacy key that never existed in the schema.
                    continue
                new_field = new_by_key.get(key)
                if new_field is None:
                    _conflict(
                        f"Das Feld '{key}' kann nicht entfernt werden, da "
                        f"Seite '{page_title}' (Element {element.id}) danach "
                        "filtert."
                    )
                old_field = old_by_key.get(key)
                if old_field is not None and old_field.get("type") != new_field.get(
                    "type"
                ):
                    _conflict(
                        f"Der Typ des Feldes '{key}' kann nicht geändert werden, "
                        f"da Seite '{page_title}' (Element {element.id}) danach "
                        "filtert."
                    )
                try:
                    validate_field_value(db, new_field, value)
                except HTTPException as exc:
                    _conflict(
                        f"Die Schemaänderung ist nicht möglich: {exc.detail} "
                        f"(Seite '{page_title}', Element {element.id})"
                    )


def check_schema_update(
    db: Session,
    collection: Collection,
    new_fields: list[dict],
    new_title_field: str | None,
    new_slug_field: str | None,
) -> None:
    """Check whether a collection schema change is safe; raise 409 otherwise.

    Removed fields whose stored values are all ``null`` are stripped from the
    existing entry data (no data loss).
    """
    entries = list(
        db.scalars(
            select(CollectionEntry).where(
                CollectionEntry.collection_id == collection.id
            )
        )
    )
    removed_keys, filtered_data = _check_field_evolution(
        db,
        safe_field_definitions(collection.fields),
        new_fields,
        [entry.data for entry in entries],
        "Einträge",
    )

    _check_collection_element_references(db, collection, new_fields)

    validate_title_slug_fields(
        new_fields,
        new_title_field,
        new_slug_field,
        status_code=status.HTTP_409_CONFLICT,
    )

    # All checks passed: silently drop removed (all-null) keys from entry data.
    if removed_keys:
        for entry, data in zip(entries, filtered_data):
            entry.data = data


def check_component_schema_update(
    db: Session,
    component: Component,
    new_fields: list[dict],
) -> None:
    """Check whether a component schema change is safe against its instances.

    Removed fields whose stored instance values are all empty are stripped from
    the instance data (no data loss).
    """
    elements = list(
        db.scalars(
            select(PageElement)
            .where(
                PageElement.kind == ElementKind.COMPONENT,
                PageElement.data["component_id"].as_string() == str(component.id),
            )
            .order_by(PageElement.id)
        )
    )
    stored_data: list[dict[str, Any]] = []
    has_dict_data: list[bool] = []
    for element in elements:
        instance_data = (
            element.data.get("data") if isinstance(element.data, dict) else None
        )
        is_dict = isinstance(instance_data, dict)
        has_dict_data.append(is_dict)
        stored_data.append(instance_data if is_dict else {})

    removed_keys, filtered_data = _check_field_evolution(
        db,
        safe_field_definitions(component.fields),
        new_fields,
        stored_data,
        "Block-Instanzen",
    )

    if removed_keys:
        for element, data, is_dict in zip(elements, filtered_data, has_dict_data):
            # Only rewrite elements that actually have a dict instance data;
            # corrupt/missing data is not silently "repaired".
            if is_dict:
                element.data = {**element.data, "data": data}
