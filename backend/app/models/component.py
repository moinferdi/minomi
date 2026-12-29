"""Component model: reusable typed building blocks ("Blöcke")."""
from typing import TYPE_CHECKING

from sqlalchemy import JSON, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.page_element import PageElement


class Component(Base, TimestampMixin):
    """A reusable block with its own field definitions.

    ``fields`` is a list of field definitions (see PLAN §6 / AGENT §4.2).
    Components are types, not shared instances: content lives in the page
    element that uses the component.
    """

    __tablename__ = "components"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    icon: Mapped[str | None] = mapped_column(String(100), nullable=True)
    fields: Mapped[list] = mapped_column(
        JSON().with_variant(JSONB, "postgresql"), nullable=False, default=list
    )

    page_elements: Mapped[list["PageElement"]] = relationship(
        back_populates="component",
        primaryjoin=(
            "foreign(PageElement.data['component_id'].as_integer()) == Component.id"
        ),
        viewonly=True,
    )

    def __repr__(self) -> str:
        return f"<Component id={self.id} key={self.key!r}>"
