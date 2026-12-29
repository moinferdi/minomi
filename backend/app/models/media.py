"""Media model: uploaded image files (stored in the media volume)."""
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.user import User


class Media(Base, TimestampMixin):
    """Metadata of an uploaded file.

    The file itself is stored in the media directory (Docker volume);
    only metadata lives in the database. Files are served publicly under
    ``/media/<filename>``.
    """

    __tablename__ = "media"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    filename: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    original_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    alt_text: Mapped[str | None] = mapped_column(String(500), nullable=True)
    uploaded_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )

    uploaded_by: Mapped["User | None"] = relationship(back_populates="uploaded_media")

    @property
    def url(self) -> str:
        """Public URL under which the file is served (relative path)."""
        return f"/media/{self.filename}"

    def __repr__(self) -> str:
        return f"<Media id={self.id} filename={self.filename!r}>"
