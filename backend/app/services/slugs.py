"""Slug generation (ASCII transliteration) and uniqueness helpers."""
import re
import unicodedata

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import CollectionEntry

_TRANSLITERATIONS = str.maketrans(
    {
        "ä": "ae",
        "ö": "oe",
        "ü": "ue",
        "ß": "ss",
        "Ä": "ae",
        "Ö": "oe",
        "Ü": "ue",
    }
)
_NON_ALNUM = re.compile(r"[^a-z0-9]+")
_MAX_SLUG_LENGTH = 240


def slugify(value: str, *, max_length: int | None = _MAX_SLUG_LENGTH) -> str:
    """Turn ``value`` into a lowercase, hyphen-separated ASCII slug.

    The result is bounded to ``max_length`` characters (default 240) so that
    slugs always fit into the VARCHAR(255) columns, even when transliteration
    expands characters (``ä`` -> ``ae``).
    """
    text = value.translate(_TRANSLITERATIONS)
    text = unicodedata.normalize("NFKD", text)
    text = text.encode("ascii", "ignore").decode("ascii")
    text = text.lower()
    text = _NON_ALNUM.sub("-", text)
    slug = text.strip("-")
    if max_length is not None and len(slug) > max_length:
        slug = slug[:max_length].rstrip("-")
    return slug


def slug_in_use(
    db: Session,
    collection_id: int,
    slug: str,
    *,
    exclude_entry_id: int | None = None,
) -> bool:
    """Return whether ``slug`` is already used within a collection."""
    stmt = select(CollectionEntry.id).where(
        CollectionEntry.collection_id == collection_id,
        CollectionEntry.slug == slug,
    )
    if exclude_entry_id is not None:
        stmt = stmt.where(CollectionEntry.id != exclude_entry_id)
    return db.scalar(stmt) is not None


def unique_slug(
    db: Session,
    collection_id: int,
    base: str,
    *,
    exclude_entry_id: int | None = None,
) -> str:
    """Return a slug unique within a collection (``base``, ``base-2``, ...)."""
    base = slugify(base) or "eintrag"
    candidate = base
    suffix = 2
    while slug_in_use(
        db, collection_id, candidate, exclude_entry_id=exclude_entry_id
    ):
        suffix_text = f"-{suffix}"
        trimmed = base[: _MAX_SLUG_LENGTH - len(suffix_text)].rstrip("-")
        candidate = f"{trimmed}{suffix_text}"
        suffix += 1
    return candidate
