"""Page schemas: editorial pages with layout, status, SEO fields and elements."""
from datetime import datetime
from typing import Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    field_validator,
    model_validator,
)

from app.enums import ContentStatus
from app.schemas.element import ElementOut

_MAX_DB_ID = 2_147_483_647


def _normalize_title(value: str) -> str:
    stripped = value.strip()
    if not stripped:
        raise ValueError("Titel darf nicht leer sein.")
    return stripped


def _normalize_meta(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


class PageCreate(BaseModel):
    """Payload to create a page."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(
        ..., min_length=1, max_length=255, description="Titel der Seite"
    )
    slug: str = Field(
        ...,
        min_length=1,
        max_length=255,
        description="Slug der Seite (wird serverseitig normalisiert)",
    )
    layout_id: Annotated[
        StrictInt, Field(ge=1, le=_MAX_DB_ID)
    ] = Field(..., description="ID des Layouts")
    status: ContentStatus = Field(
        ContentStatus.DRAFT, description="Veröffentlichungsstatus"
    )
    meta_title: str | None = Field(
        None, max_length=255, description="SEO-Titel"
    )
    meta_description: str | None = Field(
        None, max_length=500, description="SEO-Beschreibung"
    )
    og_image_id: Annotated[
        StrictInt, Field(ge=1, le=_MAX_DB_ID)
    ] | None = Field(
        None, description="ID des OG-Bildes (Medien, optional)"
    )

    @field_validator("title")
    @classmethod
    def _strip_title(cls, value: str) -> str:
        return _normalize_title(value)

    @field_validator("meta_title", "meta_description")
    @classmethod
    def _strip_meta(cls, value: str | None) -> str | None:
        return _normalize_meta(value)


class PageUpdate(BaseModel):
    """Partial update of a page (layout switch and publish rules apply)."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(None, min_length=1, max_length=255)
    slug: str | None = Field(None, min_length=1, max_length=255)
    layout_id: Annotated[
        StrictInt, Field(ge=1, le=_MAX_DB_ID)
    ] | None = None
    status: ContentStatus | None = None
    meta_title: str | None = Field(None, max_length=255)
    meta_description: str | None = Field(None, max_length=500)
    og_image_id: Annotated[
        StrictInt, Field(ge=1, le=_MAX_DB_ID)
    ] | None = None

    @field_validator("title")
    @classmethod
    def _strip_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _normalize_title(value)

    @field_validator("meta_title", "meta_description")
    @classmethod
    def _strip_meta(cls, value: str | None) -> str | None:
        return _normalize_meta(value)

    @model_validator(mode="after")
    def _reject_null_for_non_nullable(self) -> "PageUpdate":
        for field in ("title", "slug", "layout_id", "status"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"Das Feld '{field}' darf nicht null sein.")
        return self


class PageOut(BaseModel):
    """Page response shape (without elements)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    slug: str
    layout_id: int
    status: ContentStatus
    meta_title: str | None
    meta_description: str | None
    og_image_id: int | None
    published_at: datetime | None
    created_at: datetime
    updated_at: datetime


class PageDetailOut(PageOut):
    """Page response shape including all elements."""

    elements: list[ElementOut]


class PreviewTokenOut(BaseModel):
    """Response containing a short-lived preview token for one page."""

    token: str = Field(..., description="Preview-Token (JWT)")
    expires_at: datetime = Field(..., description="Ablaufzeitpunkt (UTC)")
