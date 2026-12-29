"""Collection model: admin-defined content types (e.g. "courses")."""
from typing import TYPE_CHECKING

from sqlalchemy import JSON, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.collection_entry import CollectionEntry
    from app.models.page_element import PageElement


class Collection(Base, TimestampMixin):
    """A content type with field definitions.

    ``fields`` is a list of field definitions (see PLAN §6 / AGENT §4.2).
    ``title_field`` names the field used as display label in lists/pickers;
    ``slug_field`` names the optional text field used to derive entry slugs.
    """

    __tablename__ = "collections"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    title_field: Mapped[str | None] = mapped_column(String(100), nullable=True)
    slug_field: Mapped[str | None] = mapped_column(String(100), nullable=True)
    fields: Mapped[list] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), nullable=False, default=list
    )

    entries: Mapped[list["CollectionEntry"]] = relationship(
        back_populates="collection",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    page_elements: Mapped[list["PageElement"]] = relationship(
        back_populates="collection",
        primaryjoin=(
            "foreign(PageElement.data['collection_id'].as_integer()) == Collection.id"
        ),
        viewonly=True,
    )

    def __repr__(self) -> str:
        return f"<Collection id={self.id} key={self.key!r}>"
