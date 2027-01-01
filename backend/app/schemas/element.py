"""Page element schemas: content items inside a page slot."""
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

_MAX_DB_ID = 2_147_483_647
_MAX_POSITION = 10_000
_MAX_ELEMENT_IDS = 10_000


def _normalize_slot_key(value: str) -> str:
    stripped = value.strip()
    if not stripped:
        raise ValueError("Bereichs-Key darf nicht leer sein.")
    return stripped


class ElementCreate(BaseModel):
    """Payload to create a page element."""

    model_config = ConfigDict(extra="forbid")

    slot_key: str = Field(
        ...,
        min_length=1,
        max_length=100,
        description="Schlüssel des Bereichs im Layout",
    )
    kind: ElementKind = Field(..., description="Art des Elements")
    data: dict[str, Any] = Field(
        ..., description="Elementdaten (abhängig von der Art)"
    )
    position: Annotated[
        StrictInt, Field(ge=0, le=_MAX_POSITION)
    ] | None = Field(
        None, description="Einfügeposition im Bereich (0-basiert, optional)"
    )

    @field_validator("slot_key")
    @classmethod
    def _strip_slot_key(cls, value: str) -> str:
        return _normalize_slot_key(value)


class ElementUpdate(BaseModel):
    """Partial update of a page element (slot/position move included)."""

    model_config = ConfigDict(extra="forbid")

    slot_key: str | None = Field(
        None,
        min_length=1,
        max_length=100,
        description="Neuer Schlüssel des Bereichs im Layout",
    )
    data: dict[str, Any] | None = Field(
        None, description="Neue Elementdaten (abhängig von der Art)"
    )
    position: Annotated[
        StrictInt, Field(ge=0, le=_MAX_POSITION)
    ] | None = Field(
        None, description="Neue Position im Bereich (0-basiert)"
    )

    @field_validator("slot_key")
    @classmethod
    def _strip_slot_key(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _normalize_slot_key(value)

    @model_validator(mode="after")
    def _reject_null_for_non_nullable(self) -> "ElementUpdate":
        for field in ("slot_key", "data", "position"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"Das Feld '{field}' darf nicht null sein.")
        return self


class ElementReorder(BaseModel):
    """Payload to reorder all elements of one slot."""

    model_config = ConfigDict(extra="forbid")

    slot_key: str = Field(
        ...,
        min_length=1,
        max_length=100,
        description="Schlüssel des Bereichs im Layout",
    )
    element_ids: list[
        Annotated[StrictInt, Field(ge=1, le=_MAX_DB_ID)]
    ] = Field(
        ...,
        max_length=_MAX_ELEMENT_IDS,
        description="Element-IDs in der neuen Reihenfolge",
    )

    @field_validator("slot_key")
    @classmethod
    def _strip_slot_key(cls, value: str) -> str:
        return _normalize_slot_key(value)


class ElementOut(BaseModel):
    """Element response shape (tolerant against legacy/corrupt data)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    page_id: int
    slot_key: str
    position: int
    kind: ElementKind
    data: dict[str, Any]
    created_at: datetime
    updated_at: datetime

    @field_validator("data", mode="before")
    @classmethod
    def _normalize_data(cls, value: Any) -> dict[str, Any]:
        return value if isinstance(value, dict) else {}
