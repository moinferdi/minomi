"""Collection schemas: collections and their field definitions."""
from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class FieldType(str, Enum):
    """Supported field types of collections and components."""

    TEXT = "text"
    TEXTAREA = "textarea"
    RICHTEXT = "richtext"
    NUMBER = "number"
    BOOLEAN = "boolean"
    DATE = "date"
    DATETIME = "datetime"
    SELECT = "select"
    MULTISELECT = "multiselect"
    MEDIA = "media"
    RELATION = "relation"


class FieldDefinition(BaseModel):
    """One field of a collection or component (stored as JSONB)."""

    model_config = ConfigDict(extra="forbid")

    key: str = Field(
        ...,
        pattern=r"^[a-z][a-z0-9_]*$",
        max_length=100,
        description="Technischer Schlüssel (snake_case, unveränderlich)",
    )
    label: str = Field(..., min_length=1, max_length=255, description="Anzeige-Label")
    type: FieldType = Field(..., description="Feldtyp")
    required: bool = Field(False, description="Pflichtfeld?")
    help_text: str | None = Field(None, description="Hilfetext für das Formular")
    default: Any = Field(None, description="Standardwert beim Anlegen")
    options: dict[str, Any] = Field(
        default_factory=dict, description="Typspezifische Optionen"
    )

    @field_validator("label")
    @classmethod
    def _strip_label(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Label darf nicht leer sein.")
        return stripped


class CollectionCreate(BaseModel):
    """Payload to create a collection."""

    key: str = Field(
        ...,
        pattern=r"^[a-z][a-z0-9-]*$",
        max_length=100,
        description="Eindeutiger Schlüssel (kebab-case)",
    )
    name: str = Field(..., min_length=1, max_length=255, description="Name")
    description: str | None = Field(None, description="Beschreibung")
    title_field: str | None = Field(
        None, description="Feld-Key für Anzeige-Labels (Text/Textarea)"
    )
    slug_field: str | None = Field(
        None, description="Feld-Key für die Slug-Ableitung (Text)"
    )
    fields: list[FieldDefinition] = Field(
        ..., description="Felddefinitionen der Sammlung"
    )


class CollectionUpdate(BaseModel):
    """Partial update of a collection (schema evolution rules apply)."""

    key: str | None = Field(
        None, pattern=r"^[a-z][a-z0-9-]*$", max_length=100
    )
    name: str | None = Field(None, min_length=1, max_length=255)
    description: str | None = None
    title_field: str | None = None
    slug_field: str | None = None
    fields: list[FieldDefinition] | None = None

    @model_validator(mode="after")
    def _reject_null_for_non_nullable(self) -> "CollectionUpdate":
        for field in ("key", "name", "fields"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"Das Feld '{field}' darf nicht null sein.")
        return self


class CollectionOut(BaseModel):
    """Collection response including its field definitions and entry count."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    key: str
    name: str
    description: str | None
    title_field: str | None
    slug_field: str | None
    fields: list[FieldDefinition]
    entry_count: int
    created_at: datetime
    updated_at: datetime
