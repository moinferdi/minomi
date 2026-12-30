"""User model: administrators and editors of the CMS."""
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, Integer, String, true
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import Enum as SAEnum

from app.enums import Role
from app.models.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.media import Media
    from app.models.page import Page


class User(Base, TimestampMixin):
    """A CMS user.

    Roles:
      - ``admin``: full access including schema definitions and user management
      - ``editor``: content rights (pages, elements, entries, media); may read
        collections/components/layouts but cannot change them
    """

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(
        String(255), unique=True, index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[Role] = mapped_column(
        SAEnum(Role, native_enum=False, length=10, values_callable=lambda enum_cls: [member.value for member in enum_cls]), nullable=False
    )
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=true(), nullable=False
    )
    # Incremented on logout and password changes; access tokens carry the
    # value they were issued with, so older tokens stop working immediately.
    token_version: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )

    uploaded_media: Mapped[list["Media"]] = relationship(back_populates="uploaded_by")
    pages: Mapped[list["Page"]] = relationship(back_populates="updated_by")

    def __repr__(self) -> str:
        return f"<User id={self.id} email={self.email!r} role={self.role.value}>"
