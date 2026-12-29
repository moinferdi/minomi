"""Collection entry schemas."""
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.enums import ContentStatus


class EntryCreate(BaseModel):
    """Payload to create an entry."""

    data: dict[str, Any] = Field(
        default_factory=dict, description="Feldwerte (validiert gegen die Sammlung)"
    )
    status: ContentStatus = Field(
        ContentStatus.DRAFT, description="Veröffentlichungsstatus"
    )
    slug: str | None = Field(
        None, max_length=255, description="Optionaler Slug (überschreibt Ableitung)"
    )


class EntryUpdate(BaseModel):
    """Partial update of an entry."""

    data: dict[str, Any] | None = Field(
        None, description="Teilweise Feldwerte (werden mit den bestehenden gemischt)"
    )
    status: ContentStatus | None = Field(None, description="Veröffentlichungsstatus")
    slug: str | None = Field(None, max_length=255, description="Neuer Slug")

    @model_validator(mode="after")
    def _reject_null_for_non_nullable(self) -> "EntryUpdate":
        for field in ("data", "status"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"Das Feld '{field}' darf nicht null sein.")
        return self


class EntryOut(BaseModel):
    """Admin response shape of an entry (raw stored data)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    collection_id: int
    status: ContentStatus
    slug: str | None
    data: dict[str, Any]
    published_at: datetime | None
    created_at: datetime
    updated_at: datetime
