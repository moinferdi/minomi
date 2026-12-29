"""Collection endpoints (admin writes, editor reads)."""
from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.deps import AdminUser, DBSession, DbId, EditorUser, Pagination
from app.models import Collection, CollectionEntry
from app.schemas.collection import (
    CollectionCreate,
    CollectionOut,
    CollectionUpdate,
)
from app.services.fields import (
    validate_field_definitions,
    validate_title_slug_fields,
)
from app.services.references import collection_references, format_reference_error
from app.services.schema_rules import check_schema_update

router = APIRouter(prefix="/collections", tags=["Collections"])


def get_collection_or_404(db: DBSession, collection_id: int) -> Collection:
    collection = db.get(Collection, collection_id)
    if collection is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Sammlung mit der ID {collection_id} wurde nicht gefunden.",
        )
    return collection


def _entry_count(db: DBSession, collection_id: int) -> int:
    return db.scalar(
        select(func.count(CollectionEntry.id)).where(
            CollectionEntry.collection_id == collection_id
        )
    ) or 0


def _to_out(db: DBSession, collection: Collection) -> CollectionOut:
    return CollectionOut(
        id=collection.id,
        key=collection.key,
        name=collection.name,
        description=collection.description,
        title_field=collection.title_field,
        slug_field=collection.slug_field,
        fields=collection.fields or [],
        entry_count=_entry_count(db, collection.id),
        created_at=collection.created_at,
        updated_at=collection.updated_at,
    )


@router.get("", response_model=list[CollectionOut], summary="Sammlungen auflisten")
def list_collections(
    db: DBSession, _user: EditorUser, pagination: Pagination
) -> list[CollectionOut]:
    limit, offset = pagination
    counts = dict(
        db.execute(
            select(CollectionEntry.collection_id, func.count(CollectionEntry.id))
            .group_by(CollectionEntry.collection_id)
        ).all()
    )
    collections = db.scalars(
        select(Collection).order_by(Collection.id).limit(limit).offset(offset)
    ).all()
    return [
        CollectionOut(
            id=collection.id,
            key=collection.key,
            name=collection.name,
            description=collection.description,
            title_field=collection.title_field,
            slug_field=collection.slug_field,
            fields=collection.fields or [],
            entry_count=counts.get(collection.id, 0),
            created_at=collection.created_at,
            updated_at=collection.updated_at,
        )
        for collection in collections
    ]


@router.post(
    "",
    response_model=CollectionOut,
    status_code=status.HTTP_201_CREATED,
    summary="Sammlung anlegen (Admin)",
)
def create_collection(
    payload: CollectionCreate, db: DBSession, _user: AdminUser
) -> CollectionOut:
    if db.scalar(select(Collection).where(Collection.key == payload.key)) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Es existiert bereits eine Sammlung mit dem Key '{payload.key}'.",
        )
    fields = validate_field_definitions(payload.fields, db)
    validate_title_slug_fields(fields, payload.title_field, payload.slug_field)

    collection = Collection(
        key=payload.key,
        name=payload.name,
        description=payload.description,
        title_field=payload.title_field,
        slug_field=payload.slug_field,
        fields=fields,
    )
    db.add(collection)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Es existiert bereits eine Sammlung mit dem Key '{payload.key}'.",
        ) from None
    db.refresh(collection)
    return _to_out(db, collection)


@router.get("/{collection_id}", response_model=CollectionOut, summary="Sammlung abrufen")
def read_collection(collection_id: DbId, db: DBSession, _user: EditorUser) -> CollectionOut:
    return _to_out(db, get_collection_or_404(db, collection_id))


@router.patch(
    "/{collection_id}",
    response_model=CollectionOut,
    summary="Sammlung bearbeiten (Admin)",
)
def update_collection(
    collection_id: DbId, payload: CollectionUpdate, db: DBSession, _user: AdminUser
) -> CollectionOut:
    collection = get_collection_or_404(db, collection_id)
    data = payload.model_dump(exclude_unset=True)

    if "key" in data and data["key"] != collection.key:
        other = db.scalar(
            select(Collection).where(
                Collection.key == data["key"], Collection.id != collection.id
            )
        )
        if other is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Es existiert bereits eine Sammlung mit dem Key '{data['key']}'.",
            )

    new_fields = collection.fields if isinstance(collection.fields, list) else []
    fields_provided = "fields" in data and data["fields"] is not None
    if fields_provided:
        new_fields = validate_field_definitions(
            data["fields"], db, self_collection_id=collection.id
        )
    new_title = data["title_field"] if "title_field" in data else collection.title_field
    new_slug = data["slug_field"] if "slug_field" in data else collection.slug_field

    if fields_provided:
        check_schema_update(db, collection, new_fields, new_title, new_slug)
    else:
        validate_title_slug_fields(
            collection.fields if isinstance(collection.fields, list) else [],
            new_title,
            new_slug,
        )

    if "key" in data:
        collection.key = data["key"]
    if "name" in data:
        collection.name = data["name"]
    if "description" in data:
        collection.description = data["description"]
    collection.title_field = new_title
    collection.slug_field = new_slug
    if fields_provided:
        collection.fields = new_fields
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Die Sammlung konnte nicht gespeichert werden. Bitte prüfe Key und Referenzen.",
        ) from None
    db.refresh(collection)
    return _to_out(db, collection)


@router.delete(
    "/{collection_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Sammlung löschen (Admin)",
)
def delete_collection(collection_id: DbId, db: DBSession, _user: AdminUser) -> None:
    collection = get_collection_or_404(db, collection_id)
    references = collection_references(db, collection.id)
    if references:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=format_reference_error("Die Sammlung", references),
        )
    db.delete(collection)
    db.commit()
