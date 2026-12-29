"""Collection entry model: a concrete item of a collection."""
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import JSON, DateTime, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import Enum as SAEnum

from app.enums import ContentStatus
from app.models.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.collection import Collection


class CollectionEntry(Base, TimestampMixin):
    """An entry of a collection; ``data`` is validated against its fields."""

    __tablename__ = "collection_entries"
    __table_args__ = (
        UniqueConstraint("collection_id", "slug", name="uq_collection_entries_slug"),
        Index("ix_collection_entries_collection_status", "collection_id", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    collection_id: Mapped[int] = mapped_column(
        ForeignKey("collections.id", ondelete="CASCADE"), index=True, nullable=False
    )
    status: Mapped[ContentStatus] = mapped_column(
        SAEnum(ContentStatus, native_enum=False, length=10, values_callable=lambda enum_cls: [member.value for member in enum_cls]),
        nullable=False,
        default=ContentStatus.DRAFT,
    )
    slug: Mapped[str | None] = mapped_column(String(255), nullable=True)
    data: Mapped[dict] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), nullable=False, default=dict
    )
    published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    collection: Mapped["Collection"] = relationship(back_populates="entries")

    def __repr__(self) -> str:
        return (
            f"<CollectionEntry id={self.id} collection_id={self.collection_id} "
            f"status={self.status.value}>"
        )
