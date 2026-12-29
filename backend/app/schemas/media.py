"""Media schemas (upload metadata, list/update responses)."""
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class MediaOut(BaseModel):
    """Media response – metadata plus the public URL of the stored file."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    filename: str
    original_filename: str | None
    url: str
    content_type: str
    size_bytes: int
    alt_text: str | None
    created_at: datetime


class MediaUpdate(BaseModel):
    """Partial update of media metadata."""

    alt_text: str | None = Field(None, max_length=500)
    original_filename: str | None = Field(None, max_length=255)
