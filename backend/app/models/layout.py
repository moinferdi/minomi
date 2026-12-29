"""Layout model: page structure made of ordered slots with constraints."""
from typing import TYPE_CHECKING

from sqlalchemy import JSON, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.page import Page


class Layout(Base, TimestampMixin):
    """A page layout.

    ``slots`` is a list of slot definitions::

        [{"key": "main", "label": "Hauptbereich",
          "allowed_kinds": ["text", "image", "component", "collection",
                            "collection_item"],
          "allowed_component_ids": null, "max_elements": null}]

    Layouts describe structure only; page content lives on the page.
    """

    __tablename__ = "layouts"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    slots: Mapped[list] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), nullable=False, default=list
    )

    pages: Mapped[list["Page"]] = relationship(back_populates="layout")

    def __repr__(self) -> str:
        return f"<Layout id={self.id} key={self.key!r}>"
