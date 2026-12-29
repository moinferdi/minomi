"""Page model: editorial page with slug, layout, SEO data and status."""
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import Enum as SAEnum

from app.enums import ContentStatus
from app.models.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.layout import Layout
    from app.models.media import Media
    from app.models.page_element import PageElement
    from app.models.user import User


class Page(Base, TimestampMixin):
    """A page using a layout; its content lives in page elements."""

    __tablename__ = "pages"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    slug: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    layout_id: Mapped[int] = mapped_column(
        ForeignKey("layouts.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    status: Mapped[ContentStatus] = mapped_column(
        SAEnum(ContentStatus, native_enum=False, length=10, values_callable=lambda enum_cls: [member.value for member in enum_cls]),
        nullable=False,
        default=ContentStatus.DRAFT,
    )
    meta_title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    meta_description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    og_image_id: Mapped[int | None] = mapped_column(
        ForeignKey("media.id", ondelete="SET NULL"), nullable=True
    )
    published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    layout: Mapped["Layout"] = relationship(back_populates="pages")
    og_image: Mapped["Media | None"] = relationship()
    updated_by: Mapped["User | None"] = relationship(back_populates="pages")
    elements: Mapped[list["PageElement"]] = relationship(
        back_populates="page",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="PageElement.position",
    )

    def __repr__(self) -> str:
        return f"<Page id={self.id} slug={self.slug!r} status={self.status.value}>"
