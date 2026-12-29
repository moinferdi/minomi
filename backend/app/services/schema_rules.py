"""Safe schema evolution rules for collections (409 instead of data loss)."""
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Collection, CollectionEntry
from app.services.fields import (
    validate_entry_data_with_fields,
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
    old_fields = [field for field in (collection.fields or []) if isinstance(field, dict)]
    old_by_key = {field["key"]: field for field in old_fields}
    new_by_key = {field["key"]: field for field in new_fields}

    entries = list(
        db.scalars(
            select(CollectionEntry).where(
                CollectionEntry.collection_id == collection.id
            )
        )
    )

    removed_keys: list[str] = []
    for key in old_by_key:
        if key not in new_by_key:
            if any(_has_value(entry.data.get(key)) for entry in entries):
                _conflict(
                    f"Das Feld '{key}' kann nicht entfernt werden, da Einträge "
                    "einen Wert dafür gespeichert haben."
                )
            removed_keys.append(key)

    for key, old_field in old_by_key.items():
        new_field = new_by_key.get(key)
        if new_field is None:
            continue
        if old_field.get("type") != new_field.get("type"):
            if any(_has_value(entry.data.get(key)) for entry in entries):
                _conflict(
                    f"Der Typ des Feldes '{key}' kann nicht geändert werden, "
                    "da Einträge einen Wert dafür gespeichert haben."
                )

    for key, old_field in old_by_key.items():
        new_field = new_by_key.get(key)
        if new_field is None:
            continue
        if old_field.get("type") not in ("select", "multiselect"):
            continue
        if new_field.get("type") != old_field.get("type"):
            continue
        old_values = {
            choice["value"]
            for choice in (old_field.get("options") or {}).get("choices", [])
        }
        new_values = {
            choice["value"]
            for choice in (new_field.get("options") or {}).get("choices", [])
        }
        removed_choices = sorted(old_values - new_values)
        for value in removed_choices:
            used = False
            for entry in entries:
                stored = entry.data.get(key)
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
                    "Einträgen verwendet und kann nicht entfernt werden."
                )

    for key, new_field in new_by_key.items():
        if key in old_by_key:
            continue
        if new_field.get("required") and entries:
            _conflict(
                f"Das neue Pflichtfeld '{key}' kann nicht angelegt werden, da "
                "bereits Einträge existieren."
            )

    for key, old_field in old_by_key.items():
        new_field = new_by_key.get(key)
        if new_field is None:
            continue
        if new_field.get("required") and not old_field.get("required"):
            for entry in entries:
                if _is_empty(entry.data.get(key)):
                    _conflict(
                        f"Das Feld '{key}' kann nicht zum Pflichtfeld werden, "
                        "da nicht alle Einträge einen Wert besitzen."
                    )

    # Validate all existing entries against the resulting schema (covers
    # max_length shrinking, min/max changes, removed choices, ...).
    filtered_data: list[dict[str, Any]] = []
    for entry in entries:
        data = {
            key: value
            for key, value in entry.data.items()
            if key not in removed_keys
        }
        try:
            validate_entry_data_with_fields(db, new_fields, data)
        except HTTPException as exc:
            _conflict(f"Die Schemaänderung ist nicht möglich: {exc.detail}")
        filtered_data.append(data)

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
