"""Component ("Blöcke") schemas: reusable blocks and their field definitions."""
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.collection import MAX_FIELDS, FieldDefinition, FieldDefinitionOut


def _normalize_name(value: str) -> str:
    stripped = value.strip()
    if not stripped:
        raise ValueError("Name darf nicht leer sein.")
    return stripped


def _normalize_icon(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


class ComponentCreate(BaseModel):
    """Payload to create a component."""

    model_config = ConfigDict(extra="forbid")

    key: str = Field(
        ...,
        pattern=r"^[a-z][a-z0-9-]*$",
        max_length=100,
        description="Eindeutiger Schlüssel (kebab-case)",
    )
    name: str = Field(..., min_length=1, max_length=255, description="Name")
    description: str | None = Field(None, description="Beschreibung")
    icon: str | None = Field(
        None, max_length=100, description="Lucide-Icon-Name (nur UI)"
    )
    fields: list[FieldDefinition] = Field(
        ..., max_length=MAX_FIELDS, description="Felddefinitionen des Blocks"
    )

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        return _normalize_name(value)

    @field_validator("icon")
    @classmethod
    def _strip_icon(cls, value: str | None) -> str | None:
        return _normalize_icon(value)


class ComponentUpdate(BaseModel):
    """Partial update of a component (schema evolution rules apply)."""

    model_config = ConfigDict(extra="forbid")

    key: str | None = Field(None, pattern=r"^[a-z][a-z0-9-]*$", max_length=100)
    name: str | None = Field(None, min_length=1, max_length=255)
    description: str | None = None
    icon: str | None = Field(None, max_length=100)
    fields: list[FieldDefinition] | None = Field(None, max_length=MAX_FIELDS)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _normalize_name(value)

    @field_validator("icon")
    @classmethod
    def _strip_icon(cls, value: str | None) -> str | None:
        return _normalize_icon(value)

    @model_validator(mode="after")
    def _reject_null_for_non_nullable(self) -> "ComponentUpdate":
        for field in ("key", "name", "fields"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"Das Feld '{field}' darf nicht null sein.")
        return self


class ComponentOut(BaseModel):
    """Component response including its field definitions and usage count."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    key: str
    name: str
    description: str | None
    icon: str | None
    fields: list[FieldDefinitionOut]
    usage_count: int
    created_at: datetime
    updated_at: datetime

    @field_validator("fields", mode="before")
    @classmethod
    def _normalize_fields(cls, value):
        return value if isinstance(value, list) else []
