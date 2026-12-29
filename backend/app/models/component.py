"""Component model: reusable typed building blocks ("Blöcke")."""
from sqlalchemy import JSON, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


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

    def __repr__(self) -> str:
        return f"<Component id={self.id} key={self.key!r}>"
