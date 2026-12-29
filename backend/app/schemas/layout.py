"""Layout schemas: page structure made of ordered slots with constraints."""
from datetime import datetime
from typing import Annotated, Any

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    field_validator,
    model_validator,
)

from app.enums import ElementKind

#: Upper bounds keep payloads and JSONB documents small (admin-only input, but
#: unbounded lists would allow huge responses and slow queries).
MAX_SLOTS = 50
MAX_COMPONENT_IDS = 200
MAX_ELEMENTS_LIMIT = 1000
_MAX_DB_ID = 2_147_483_647


class SlotDefinition(BaseModel):
    """One slot (Bereich) of a layout (stored as JSONB)."""

    model_config = ConfigDict(extra="forbid")

    key: str = Field(
        ...,
        pattern=r"^[a-z][a-z0-9_]*$",
        max_length=100,
        description="Technischer Schlüssel des Bereichs (snake_case)",
    )
    label: str = Field(..., min_length=1, max_length=255, description="Anzeige-Label")
    allowed_kinds: list[ElementKind] = Field(
        ...,
        description="Erlaubte Element-Arten im Bereich",
    )
    allowed_component_ids: (
        list[Annotated[StrictInt, Field(ge=1, le=_MAX_DB_ID)]] | None
    ) = Field(
        None,
        max_length=MAX_COMPONENT_IDS,
        description="Erlaubte Block-IDs (null = alle Blöcke)",
    )
    max_elements: Annotated[
        StrictInt, Field(ge=1, le=MAX_ELEMENTS_LIMIT)
    ] | None = Field(
        None, description="Maximale Anzahl Elemente im Bereich (null = unbegrenzt)"
    )

    @field_validator("label")
    @classmethod
    def _strip_label(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Label darf nicht leer sein.")
        return stripped

    @field_validator("allowed_kinds")
    @classmethod
    def _validate_allowed_kinds(cls, value: list[ElementKind]) -> list[ElementKind]:
        if not value:
            raise ValueError("muss mindestens eine Element-Art enthalten.")
        if len(set(value)) != len(value):
            raise ValueError("enthält eine Element-Art doppelt.")
        return value

    @field_validator("allowed_component_ids")
    @classmethod
    def _validate_component_ids(
        cls, value: list[StrictInt] | None
    ) -> list[StrictInt] | None:
        if value is None:
            return None
        if not value:
            return None
        if len(set(value)) != len(value):
            raise ValueError("enthält eine Block-ID doppelt.")
        return value


class LayoutCreate(BaseModel):
    """Payload to create a layout."""

    model_config = ConfigDict(extra="forbid")

    key: str = Field(
        ...,
        pattern=r"^[a-z][a-z0-9-]*$",
        max_length=100,
        description="Eindeutiger Schlüssel (kebab-case)",
    )
    name: str = Field(..., min_length=1, max_length=255, description="Name")
    description: str | None = Field(None, description="Beschreibung")
    slots: list[SlotDefinition] = Field(
        ..., max_length=MAX_SLOTS, description="Bereiche des Layouts"
    )

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Name darf nicht leer sein.")
        return stripped

    @field_validator("slots")
    @classmethod
    def _require_slots(cls, value: list[SlotDefinition]) -> list[SlotDefinition]:
        if not value:
            raise ValueError("Ein Layout benötigt mindestens einen Bereich.")
        return value


class LayoutUpdate(BaseModel):
    """Partial update of a layout (slot change rules apply)."""

    model_config = ConfigDict(extra="forbid")

    key: str | None = Field(None, pattern=r"^[a-z][a-z0-9-]*$", max_length=100)
    name: str | None = Field(None, min_length=1, max_length=255)
    description: str | None = None
    slots: list[SlotDefinition] | None = Field(None, max_length=MAX_SLOTS)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("Name darf nicht leer sein.")
        return stripped

    @field_validator("slots")
    @classmethod
    def _require_slots(
        cls, value: list[SlotDefinition] | None
    ) -> list[SlotDefinition] | None:
        if value is not None and not value:
            raise ValueError("Ein Layout benötigt mindestens einen Bereich.")
        return value

    @model_validator(mode="after")
    def _reject_null_for_non_nullable(self) -> "LayoutUpdate":
        for field in ("key", "name", "slots"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"Das Feld '{field}' darf nicht null sein.")
        return self


class LegacySlotDefinition(BaseModel):
    """Tolerant read model for slots stored before strict validation existed.

    Only used in responses: legacy/corrupt rows may miss fields, contain
    unknown kinds or non-integer ids. All writes still go through
    ``SlotDefinition``.
    """

    model_config = ConfigDict(extra="ignore")

    key: str
    label: str
    allowed_kinds: list[ElementKind] = Field(
        default_factory=lambda: list(ElementKind)
    )
    allowed_component_ids: list[int] | None = None
    max_elements: int | None = None

    @model_validator(mode="before")
    @classmethod
    def _normalize_legacy(cls, value: Any) -> Any:
        if not isinstance(value, dict):
            return {"key": "", "label": ""}
        raw_kinds = value.get("allowed_kinds")
        if isinstance(raw_kinds, list):
            kinds = []
            for kind in raw_kinds:
                if isinstance(kind, ElementKind):
                    kind = kind.value
                if isinstance(kind, str) and kind in ElementKind._value2member_map_:
                    if kind not in kinds:
                        kinds.append(kind)
            allowed_kinds = kinds or [k.value for k in ElementKind]
        else:
            allowed_kinds = [k.value for k in ElementKind]
        raw_ids = value.get("allowed_component_ids")
        ids: list[int] | None = None
        if isinstance(raw_ids, list):
            valid_ids = [
                item
                for item in raw_ids
                if isinstance(item, int)
                and not isinstance(item, bool)
                and 1 <= item <= _MAX_DB_ID
            ]
            ids = valid_ids or None
        max_elements = value.get("max_elements")
        if not (
            isinstance(max_elements, int)
            and not isinstance(max_elements, bool)
            and 1 <= max_elements <= MAX_ELEMENTS_LIMIT
        ):
            max_elements = None
        key = value.get("key")
        label = value.get("label")
        return {
            "key": key if isinstance(key, str) else "",
            "label": label if isinstance(label, str) else "",
            "allowed_kinds": allowed_kinds,
            "allowed_component_ids": ids,
            "max_elements": max_elements,
        }


class LayoutOut(BaseModel):
    """Layout response including its slots and page count."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    key: str
    name: str
    description: str | None
    slots: list[LegacySlotDefinition]
    page_count: int
    created_at: datetime
    updated_at: datetime

    @field_validator("slots", mode="before")
    @classmethod
    def _filter_non_dict_slots(cls, value: Any) -> Any:
        if not isinstance(value, list):
            return []
        return [slot for slot in value if isinstance(slot, dict)]
