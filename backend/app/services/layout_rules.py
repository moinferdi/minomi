"""Layout rules: slot validation and safe slot change checks (409 on data loss)."""
from fastapi import HTTPException, status
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.enums import ElementKind
from app.models import Component, Layout, Page, PageElement
from app.schemas.layout import SlotDefinition
from app.services.fields import _german_pydantic_message


def _error(
    message: str, status_code: int = status.HTTP_422_UNPROCESSABLE_CONTENT
) -> None:
    raise HTTPException(status_code=status_code, detail=message)


def validate_slots(
    slots: list[SlotDefinition | dict], db: Session
) -> list[dict]:
    """Validate and normalize slot definitions; raise 422 on invalid input."""
    if not isinstance(slots, list):
        _error("Bereiche müssen eine Liste sein.")
    if not slots:
        _error("Ein Layout benötigt mindestens einen Bereich.")

    normalized: list[dict] = []
    seen_keys: set[str] = set()
    for raw in slots:
        if isinstance(raw, dict):
            try:
                slot = SlotDefinition.model_validate(raw)
            except ValidationError as exc:
                first = exc.errors()[0]
                loc = ".".join(str(part) for part in first["loc"])
                message = _german_pydantic_message(first)
                _error(f"Bereich ({loc or 'Slot'}): {message}")
        elif isinstance(raw, SlotDefinition):
            slot = raw
        else:
            _error("Ungültige Bereichsdefinition.")
        if slot.key in seen_keys:
            _error(f"Der Bereichs-Key '{slot.key}' wird mehrfach verwendet.")
        seen_keys.add(slot.key)
        normalized.append(
            {
                "key": slot.key,
                "label": slot.label,
                "allowed_kinds": [kind.value for kind in slot.allowed_kinds],
                "allowed_component_ids": slot.allowed_component_ids,
                "max_elements": slot.max_elements,
            }
        )

    referenced_ids: list[int] = []
    for slot in normalized:
        for component_id in slot["allowed_component_ids"] or []:
            referenced_ids.append(component_id)
    if referenced_ids:
        existing_ids = set(
            db.scalars(
                select(Component.id).where(Component.id.in_(referenced_ids))
            ).all()
        )
        for slot in normalized:
            for component_id in slot["allowed_component_ids"] or []:
                if component_id not in existing_ids:
                    _error(
                        f"Block mit der ID {component_id} existiert nicht "
                        f"(Bereich '{slot['key']}')."
                    )
    return normalized


def _component_id(element: PageElement) -> int | None:
    data = element.data if isinstance(element.data, dict) else {}
    value = data.get("component_id")
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def check_layout_slot_changes(
    db: Session, layout: Layout, new_slots: list[dict]
) -> None:
    """Ensure a slot change does not invalidate existing page elements.

    Collects all conflicts across slots/rules and raises a single 409 with a
    German message listing the blocking pages and elements.
    """
    rows = db.execute(
        select(PageElement, Page.title)
        .join(Page, PageElement.page_id == Page.id)
        .where(Page.layout_id == layout.id)
        .order_by(PageElement.id)
    ).all()
    elements_by_slot: dict[str, list[tuple[PageElement, str]]] = {}
    elements_by_page_slot: dict[tuple[int, str], list[tuple[PageElement, str]]] = {}
    for element, page_title in rows:
        elements_by_slot.setdefault(element.slot_key, []).append((element, page_title))
        elements_by_page_slot.setdefault(
            (element.page_id, element.slot_key), []
        ).append((element, page_title))

    old_slots = layout.slots if isinstance(layout.slots, list) else []
    old_by_key = {
        slot.get("key"): slot
        for slot in old_slots
        if isinstance(slot, dict) and isinstance(slot.get("key"), str)
    }
    new_by_key = {slot["key"]: slot for slot in new_slots}
    messages: list[str] = []

    for key in old_by_key:
        if key in new_by_key:
            continue
        slot_elements = elements_by_slot.get(key) or []
        if not slot_elements:
            continue
        refs = ", ".join(
            f"Seite '{title}' (Element {element.id})"
            for element, title in slot_elements
        )
        messages.append(
            f"Der Bereich '{key}' kann nicht entfernt werden, da noch "
            f"Seitenelemente existieren: {refs}"
        )

    for key, new_slot in new_by_key.items():
        if key not in old_by_key:
            continue
        slot_elements = elements_by_slot.get(key) or []
        if not slot_elements:
            continue
        allowed_kinds = set(new_slot.get("allowed_kinds") or [])
        blocked_kinds = [
            (element, title)
            for element, title in slot_elements
            if element.kind.value not in allowed_kinds
        ]
        if blocked_kinds:
            refs = ", ".join(
                f"Seite '{title}' (Element {element.id}, Art '{element.kind.value}')"
                for element, title in blocked_kinds
            )
            messages.append(
                f"Die erlaubten Element-Arten des Bereichs '{key}' können nicht "
                f"eingeschränkt werden: {refs}"
            )
        allowed_components = new_slot.get("allowed_component_ids")
        if allowed_components is not None:
            blocked_components = [
                (element, title)
                for element, title in slot_elements
                if element.kind == ElementKind.COMPONENT
                and _component_id(element) not in allowed_components
            ]
            if blocked_components:
                refs = ", ".join(
                    f"Seite '{title}' (Element {element.id}, Block-ID "
                    f"{_component_id(element) or 'unbekannt'})"
                    for element, title in blocked_components
                )
                messages.append(
                    f"Die erlaubten Blöcke des Bereichs '{key}' können nicht "
                    f"eingeschränkt werden: {refs}"
                )
        max_elements = new_slot.get("max_elements")
        if max_elements is not None:
            # max_elements is a per-page limit: check each page separately.
            violating: list[str] = []
            for (_page_id, slot_key), page_elements in elements_by_page_slot.items():
                if slot_key != key or len(page_elements) <= max_elements:
                    continue
                title = page_elements[0][1]
                element_ids = ", ".join(
                    f"Element {element.id}" for element, _ in page_elements
                )
                count = len(page_elements)
                label = "1 Element" if count == 1 else f"{count} Elemente"
                violating.append(
                    f"Seite '{title}' ({label}: {element_ids})"
                )
            if violating:
                refs = ", ".join(violating)
                limit_label = (
                    "1 Element" if max_elements == 1 else f"{max_elements} Elemente"
                )
                messages.append(
                    f"Die maximale Anzahl an Elementen des Bereichs '{key}' darf "
                    f"nicht auf {limit_label} verringert werden: {refs}"
                )

    if messages:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="; ".join(messages)
        )
