"""Collection entry endpoints (editors+)."""
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.deps import DBSession, DbId, EditorUser, Pagination
from app.api.v1.endpoints.collections import get_collection_or_404
from app.enums import ContentStatus
from app.models import Collection, CollectionEntry
from app.schemas.entry import EntryCreate, EntryOut, EntryUpdate
from app.services.fields import validate_entry_data
from app.services.references import entry_references, format_reference_error
from app.services.slugs import slug_in_use, slugify, unique_slug

router = APIRouter(prefix="/collections/{collection_id}/entries", tags=["Entries"])

# Explicit column map: never resolve user-derived keys via getattr().
_SORT_FIXED: dict[str, object] = {
    "id": CollectionEntry.id,
    "slug": CollectionEntry.slug,
    "published_at": CollectionEntry.published_at,
    "created_at": CollectionEntry.created_at,
    "updated_at": CollectionEntry.updated_at,
}

_ENTRY_UNIQUE_CONFLICT = (
    "Der Slug wird in dieser Sammlung bereits verwendet. Bitte versuche es erneut."
)


def _get_entry(db: DBSession, collection_id: int, entry_id: int) -> CollectionEntry:
    entry = db.get(CollectionEntry, entry_id)
    if entry is None or entry.collection_id != collection_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Eintrag mit der ID {entry_id} wurde in dieser Sammlung nicht gefunden.",
        )
    return entry


def _parse_sort(
    collection: Collection, sort: str | None
) -> tuple[str, bool] | None:
    if not sort:
        return None
    if ":" not in sort:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Sortierung muss das Format 'feld:asc' oder 'feld:desc' haben.",
        )
    key, direction = sort.split(":", 1)
    direction = direction.lower()
    if direction not in ("asc", "desc"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Sortierrichtung muss 'asc' oder 'desc' sein.",
        )
    field_keys = {
        field["key"]
        for field in (collection.fields if isinstance(collection.fields, list) else [])
        if isinstance(field, dict) and isinstance(field.get("key"), str)
    }
    if key not in _SORT_FIXED and key not in field_keys:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Unbekanntes Sortierfeld '{key}'.",
        )
    return key, direction == "desc"


def _like_pattern(term: str) -> str:
    """Escape LIKE wildcards so that %, _ and \\ are matched literally."""
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _resolve_explicit_slug(
    db: DBSession,
    collection: Collection,
    raw_slug: str,
    *,
    exclude_entry_id: int | None = None,
) -> str:
    slug = slugify(raw_slug)
    if not slug:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Der Slug darf nicht leer sein.",
        )
    if slug_in_use(
        db, collection.id, slug, exclude_entry_id=exclude_entry_id
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Der Slug '{slug}' wird in dieser Sammlung bereits verwendet.",
        )
    return slug


def _derive_slug(
    db: DBSession,
    collection: Collection,
    data: dict,
    *,
    exclude_entry_id: int | None = None,
) -> str | None:
    if not collection.slug_field:
        return None
    value = data.get(collection.slug_field)
    if not isinstance(value, str) or not value.strip():
        return None
    return unique_slug(
        db, collection.id, value, exclude_entry_id=exclude_entry_id
    )


@router.get("", response_model=list[EntryOut], summary="Einträge auflisten")
def list_entries(
    collection_id: DbId,
    db: DBSession,
    _user: EditorUser,
    pagination: Pagination,
    status_filter: ContentStatus | None = Query(None, alias="status"),
    q: str | None = None,
    sort: str | None = None,
) -> list[CollectionEntry]:
    collection = get_collection_or_404(db, collection_id)
    limit, offset = pagination
    stmt = select(CollectionEntry).where(
        CollectionEntry.collection_id == collection.id
    )
    if status_filter is not None:
        stmt = stmt.where(CollectionEntry.status == status_filter)
    if q and collection.title_field:
        pattern = _like_pattern(q.strip())
        stmt = stmt.where(
            CollectionEntry.data[collection.title_field]
            .as_string()
            .ilike(pattern, escape="\\")
        )
    parsed_sort = _parse_sort(collection, sort)
    if parsed_sort is None:
        stmt = stmt.order_by(CollectionEntry.id.asc())
    else:
        key, descending = parsed_sort
        column = _SORT_FIXED.get(key)
        if column is None:
            column = CollectionEntry.data[key]
        stmt = stmt.order_by(column.desc() if descending else column.asc())
    stmt = stmt.limit(limit).offset(offset)
    return list(db.scalars(stmt))


@router.post(
    "",
    response_model=EntryOut,
    status_code=status.HTTP_201_CREATED,
    summary="Eintrag anlegen",
)
def create_entry(
    collection_id: DbId,
    payload: EntryCreate,
    db: DBSession,
    _user: EditorUser,
) -> CollectionEntry:
    collection = get_collection_or_404(db, collection_id)
    data = validate_entry_data(db, collection, payload.data)

    if payload.slug is not None:
        slug = _resolve_explicit_slug(db, collection, payload.slug)
    else:
        slug = _derive_slug(db, collection, data)

    published_at = (
        datetime.now(timezone.utc)
        if payload.status == ContentStatus.PUBLISHED
        else None
    )
    entry = CollectionEntry(
        collection_id=collection.id,
        status=payload.status,
        slug=slug,
        data=data,
        published_at=published_at,
    )
    db.add(entry)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=_ENTRY_UNIQUE_CONFLICT
        ) from None
    db.refresh(entry)
    return entry


@router.get("/{entry_id}", response_model=EntryOut, summary="Eintrag abrufen")
def read_entry(
    collection_id: DbId, entry_id: DbId, db: DBSession, _user: EditorUser
) -> CollectionEntry:
    get_collection_or_404(db, collection_id)
    return _get_entry(db, collection_id, entry_id)


@router.patch("/{entry_id}", response_model=EntryOut, summary="Eintrag bearbeiten")
def update_entry(
    collection_id: DbId,
    entry_id: DbId,
    payload: EntryUpdate,
    db: DBSession,
    _user: EditorUser,
) -> CollectionEntry:
    collection = get_collection_or_404(db, collection_id)
    entry = _get_entry(db, collection_id, entry_id)
    data_update = payload.model_dump(exclude_unset=True)

    if "data" in data_update and data_update["data"] is not None:
        merged = dict(entry.data or {})
        merged.update(data_update["data"])
        entry.data = validate_entry_data(db, collection, merged)
        # Re-derive the slug from the slug field when it is not overridden.
        if (
            collection.slug_field
            and collection.slug_field in data_update["data"]
            and "slug" not in data_update
        ):
            entry.slug = _derive_slug(
                db, collection, entry.data, exclude_entry_id=entry.id
            )

    if "slug" in data_update:
        new_slug = data_update["slug"]
        if new_slug is None:
            entry.slug = _derive_slug(
                db, collection, entry.data, exclude_entry_id=entry.id
            )
        else:
            entry.slug = _resolve_explicit_slug(
                db, collection, new_slug, exclude_entry_id=entry.id
            )

    if "status" in data_update and data_update["status"] is not None:
        new_status = data_update["status"]
        entry.status = new_status
        if new_status == ContentStatus.PUBLISHED:
            if entry.published_at is None:
                entry.published_at = datetime.now(timezone.utc)
        else:
            entry.published_at = None

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=_ENTRY_UNIQUE_CONFLICT
        ) from None
    db.refresh(entry)
    return entry


@router.delete(
    "/{entry_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Eintrag löschen",
)
def delete_entry(
    collection_id: DbId, entry_id: DbId, db: DBSession, _user: EditorUser
) -> None:
    get_collection_or_404(db, collection_id)
    entry = _get_entry(db, collection_id, entry_id)
    references = entry_references(db, entry)
    if references:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=format_reference_error("Der Eintrag", references),
        )
    db.delete(entry)
    db.commit()
