"""PageElement model: content inside a page slot (text, image, block, ...)."""
from typing import TYPE_CHECKING

from sqlalchemy import JSON, ForeignKey, Index, Integer, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import Enum as SAEnum

from app.enums import ElementKind
from app.models.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.collection import Collection
    from app.models.component import Component
    from app.models.page import Page


class PageElement(Base, TimestampMixin):
    """One content element inside a slot of a page.

    ``data`` is validated according to ``kind`` (see PLAN §3.5 / AGENT §4.3).
    """

    __tablename__ = "page_elements"
    __table_args__ = (
        Index("ix_page_elements_page_slot_position", "page_id", "slot_key", "position"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    page_id: Mapped[int] = mapped_column(
        ForeignKey("pages.id", ondelete="CASCADE"), index=True, nullable=False
    )
    slot_key: Mapped[str] = mapped_column(String(100), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[ElementKind] = mapped_column(
        SAEnum(ElementKind, native_enum=False, length=30, values_callable=lambda enum_cls: [member.value for member in enum_cls]), nullable=False
    )
    data: Mapped[dict] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), nullable=False, default=dict
    )

    page: Mapped["Page"] = relationship(back_populates="elements")
    component: Mapped["Component | None"] = relationship(
        back_populates="page_elements",
        primaryjoin="foreign(PageElement.data['component_id'].as_integer()) == Component.id",
        viewonly=True,
    )
    collection: Mapped["Collection | None"] = relationship(
        back_populates="page_elements",
        primaryjoin="foreign(PageElement.data['collection_id'].as_integer()) == Collection.id",
        viewonly=True,
    )

    def __repr__(self) -> str:
        return (
            f"<PageElement id={self.id} page_id={self.page_id} "
            f"slot={self.slot_key!r} kind={self.kind.value}>"
        )
