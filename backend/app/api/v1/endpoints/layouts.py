"""Layout endpoints (admin writes, editor reads)."""
from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.deps import AdminUser, DBSession, DbId, EditorUser, Pagination
from app.models import Layout, Page
from app.schemas.layout import LayoutCreate, LayoutOut, LayoutUpdate
from app.services.layout_rules import check_layout_slot_changes, validate_slots
from app.services.references import format_reference_error, layout_references

router = APIRouter(prefix="/layouts", tags=["Layouts"])


def get_layout_or_404(db: DBSession, layout_id: int) -> Layout:
    layout = db.get(Layout, layout_id)
    if layout is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Layout mit der ID {layout_id} wurde nicht gefunden.",
        )
    return layout


def _page_count(db: DBSession, layout_id: int) -> int:
    return db.scalar(
        select(func.count(Page.id)).where(Page.layout_id == layout_id)
    ) or 0


def _to_out(db: DBSession, layout: Layout) -> LayoutOut:
    return LayoutOut(
        id=layout.id,
        key=layout.key,
        name=layout.name,
        description=layout.description,
        slots=layout.slots or [],
        page_count=_page_count(db, layout.id),
        created_at=layout.created_at,
        updated_at=layout.updated_at,
    )


@router.get("", response_model=list[LayoutOut], summary="Layouts auflisten")
def list_layouts(
    db: DBSession, _user: EditorUser, pagination: Pagination
) -> list[LayoutOut]:
    limit, offset = pagination
    counts = dict(
        db.execute(
            select(Page.layout_id, func.count(Page.id)).group_by(Page.layout_id)
        ).all()
    )
    layouts = db.scalars(
        select(Layout).order_by(Layout.id).limit(limit).offset(offset)
    ).all()
    return [
        LayoutOut(
            id=layout.id,
            key=layout.key,
            name=layout.name,
            description=layout.description,
            slots=layout.slots or [],
            page_count=counts.get(layout.id, 0),
            created_at=layout.created_at,
            updated_at=layout.updated_at,
        )
        for layout in layouts
    ]


@router.post(
    "",
    response_model=LayoutOut,
    status_code=status.HTTP_201_CREATED,
    summary="Layout anlegen (Admin)",
)
def create_layout(
    payload: LayoutCreate, db: DBSession, _user: AdminUser
) -> LayoutOut:
    if db.scalar(select(Layout).where(Layout.key == payload.key)) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Es existiert bereits ein Layout mit dem Key '{payload.key}'.",
        )
    slots = validate_slots(payload.slots, db)

    layout = Layout(
        key=payload.key,
        name=payload.name,
        description=payload.description,
        slots=slots,
    )
    db.add(layout)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Es existiert bereits ein Layout mit dem Key '{payload.key}'.",
        ) from None
    db.refresh(layout)
    return _to_out(db, layout)


@router.get("/{layout_id}", response_model=LayoutOut, summary="Layout abrufen")
def read_layout(layout_id: DbId, db: DBSession, _user: EditorUser) -> LayoutOut:
    return _to_out(db, get_layout_or_404(db, layout_id))


@router.patch(
    "/{layout_id}",
    response_model=LayoutOut,
    summary="Layout bearbeiten (Admin)",
)
def update_layout(
    layout_id: DbId, payload: LayoutUpdate, db: DBSession, _user: AdminUser
) -> LayoutOut:
    layout = get_layout_or_404(db, layout_id)
    data = payload.model_dump(exclude_unset=True)

    if "key" in data and data["key"] != layout.key:
        other = db.scalar(
            select(Layout).where(
                Layout.key == data["key"], Layout.id != layout.id
            )
        )
        if other is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Es existiert bereits ein Layout mit dem Key '{data['key']}'.",
            )

    new_slots = None
    if "slots" in data:
        new_slots = validate_slots(data["slots"], db)
        check_layout_slot_changes(db, layout, new_slots)

    if "key" in data:
        layout.key = data["key"]
    if "name" in data:
        layout.name = data["name"]
    if "description" in data:
        layout.description = data["description"]
    if new_slots is not None:
        layout.slots = new_slots
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Das Layout konnte nicht gespeichert werden. Bitte prüfe Key und Referenzen.",
        ) from None
    db.refresh(layout)
    return _to_out(db, layout)


@router.delete(
    "/{layout_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Layout löschen (Admin)",
)
def delete_layout(
    layout_id: DbId, db: DBSession, _user: AdminUser
) -> None:
    layout = get_layout_or_404(db, layout_id)
    references = layout_references(db, layout.id)
    if references:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=format_reference_error("Das Layout", references),
        )
    db.delete(layout)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Das Layout kann nicht gelöscht werden, da noch Seiten darauf verweisen.",
        ) from None
