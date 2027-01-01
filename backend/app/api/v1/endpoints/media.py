"""Media endpoints: upload, list, read, update and delete (editors+)."""
from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status
from sqlalchemy import or_, select

from app.api.deps import DBSession, DbId, EditorUser, Pagination
from app.models import Media
from app.schemas.media import MediaOut, MediaUpdate
from app.services.media import (
    delete_media_file,
    max_upload_bytes,
    sanitize_image,
    sanitize_original_filename,
    store_media_file,
)
from app.services.references import format_reference_error, media_references
from sqlalchemy.exc import IntegrityError

router = APIRouter(prefix="/media", tags=["Media"])


def _get_media(db: DBSession, media_id: int) -> Media:
    media = db.get(Media, media_id)
    if media is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Medium mit der ID {media_id} wurde nicht gefunden.",
        )
    return media


@router.post(
    "",
    response_model=MediaOut,
    status_code=status.HTTP_201_CREATED,
    summary="Bild hochladen",
)
def upload_media(
    db: DBSession,
    user: EditorUser,
    file: UploadFile = File(..., description="Bilddatei (JPEG, PNG oder WebP)"),
    alt_text: str | None = Form(None, description="Alternativtext"),
) -> Media:
    """Upload a JPEG/PNG/WebP image.

    The file is decoded and re-encoded without metadata (EXIF/GPS/comments),
    so publicly served uploads cannot leak location or camera data.
    """
    if alt_text is not None and len(alt_text) > 500:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Der Alternativtext darf höchstens 500 Zeichen lang sein.",
        )

    limit = max_upload_bytes()
    data = file.file.read(limit + 1)
    if not data:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Die hochgeladene Datei ist leer.",
        )
    if len(data) > limit:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="Die Datei ist zu groß.",
        )
    processed = sanitize_image(data)
    if processed is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Es werden nur Bilder im Format JPEG, PNG oder WebP unterstützt.",
        )
    clean_data, content_type = processed

    filename = store_media_file(clean_data, content_type)
    media = Media(
        filename=filename,
        original_filename=sanitize_original_filename(file.filename),
        content_type=content_type,
        size_bytes=len(clean_data),
        alt_text=alt_text,
        uploaded_by_id=user.id,
    )
    db.add(media)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        delete_media_file(filename)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Die Datei konnte nicht gespeichert werden. Bitte versuche es erneut.",
        ) from None
    db.refresh(media)
    return media


@router.get("", response_model=list[MediaOut], summary="Medien auflisten")
def list_media(
    db: DBSession,
    _user: EditorUser,
    pagination: Pagination,
    q: str | None = None,
) -> list[Media]:
    """List media items (newest first) with optional full-text search."""
    limit, offset = pagination
    stmt = select(Media)
    if q:
        escaped = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        stmt = stmt.where(
            or_(
                Media.filename.ilike(pattern, escape="\\"),
                Media.alt_text.ilike(pattern, escape="\\"),
                Media.original_filename.ilike(pattern, escape="\\"),
            )
        )
    stmt = stmt.order_by(Media.id.desc()).limit(limit).offset(offset)
    return list(db.scalars(stmt))


@router.get("/{media_id}", response_model=MediaOut, summary="Medium abrufen")
def read_media(media_id: DbId, db: DBSession, _user: EditorUser) -> Media:
    return _get_media(db, media_id)


@router.patch("/{media_id}", response_model=MediaOut, summary="Medium bearbeiten")
def update_media(
    media_id: DbId, payload: MediaUpdate, db: DBSession, _user: EditorUser
) -> Media:
    media = _get_media(db, media_id)
    data = payload.model_dump(exclude_unset=True)
    if "original_filename" in data:
        data["original_filename"] = sanitize_original_filename(data["original_filename"])
    for field, value in data.items():
        setattr(media, field, value)
    db.commit()
    db.refresh(media)
    return media


@router.delete(
    "/{media_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Medium löschen",
)
def delete_media(media_id: DbId, db: DBSession, _user: EditorUser) -> None:
    media = _get_media(db, media_id)
    references = media_references(db, media.id)
    if references:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=format_reference_error("Das Medium", references),
        )
    filename = media.filename
    db.delete(media)
    db.commit()
    try:
        delete_media_file(filename)
    except OSError:  # pragma: no cover - filesystem error is logged, DB stays consistent
        pass
