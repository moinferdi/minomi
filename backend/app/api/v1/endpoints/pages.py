"""Page and page element endpoints (editors & admins)."""
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError

from app.api.deps import DBSession, DbId, EditorUser, Pagination
from app.core.security import create_preview_token
from app.enums import ContentStatus, ElementKind
from app.models import Layout, Media, Page, PageElement
from app.schemas.element import ElementCreate, ElementOut, ElementReorder, ElementUpdate
from app.schemas.page import (
    PageCreate,
    PageDetailOut,
    PageOut,
    PageUpdate,
    PreviewTokenOut,
)
from app.services.elements import (
    check_layout_switch,
    delete_element,
    ensure_component_allowed,
    ensure_max_elements,
    ensure_slot_kind,
    get_slot,
    insert_element,
    move_element,
    page_elements_sorted,
    reorder_elements,
    validate_element_write,
    validate_page_for_publish,
)
from app.services.slugs import slugify

router = APIRouter(prefix="/pages", tags=["Pages"])


def _like_pattern(term: str) -> str:
    """Escape LIKE wildcards so that %, _ and \\ are matched literally."""
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _commit_or_conflict(db: DBSession, detail: str) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=detail
        ) from None


def _lock_page(db: DBSession, page_id: int) -> Page:
    """Load and row-lock a page (serializes element position mutations)."""
    page = db.scalar(
        select(Page).where(Page.id == page_id).with_for_update()
    )
    if page is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Seite mit der ID {page_id} wurde nicht gefunden.",
        )
    return page


def _touch_page(page: Page, user_id: int) -> None:
    """Record the editing user and refresh the page's updated timestamp."""
    page.updated_by_id = user_id
    page.updated_at = datetime.now(timezone.utc)


def _get_page_or_404(db: DBSession, page_id: int) -> Page:
    page = db.get(Page, page_id)
    if page is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Seite mit der ID {page_id} wurde nicht gefunden.",
        )
    return page


def _get_element_or_404(
    db: DBSession, page: Page, element_id: int
) -> PageElement:
    element = db.get(PageElement, element_id)
    if element is None or element.page_id != page.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                f"Element mit der ID {element_id} wurde auf dieser Seite "
                "nicht gefunden."
            ),
        )
    return element


def _require_layout(db: DBSession, layout_id: int) -> Layout:
    layout = db.get(Layout, layout_id)
    if layout is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Layout mit der ID {layout_id} existiert nicht.",
        )
    return layout


def _ensure_media_exists(db: DBSession, media_id: int) -> None:
    if db.get(Media, media_id) is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Medium mit der ID {media_id} existiert nicht.",
        )


def _resolve_slug(
    db: DBSession, raw_slug: str, *, exclude_page_id: int | None = None
) -> str:
    slug = slugify(raw_slug)
    if not slug:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Der Slug darf nicht leer sein.",
        )
    stmt = select(Page.id).where(Page.slug == slug)
    if exclude_page_id is not None:
        stmt = stmt.where(Page.id != exclude_page_id)
    if db.scalar(stmt) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Der Slug '{slug}' wird bereits verwendet.",
        )
    return slug


def _to_detail(
    db: DBSession, page: Page, layout: Layout | None = None
) -> PageDetailOut:
    if layout is None:
        layout = db.get(Layout, page.layout_id)
    elements = page_elements_sorted(page, layout)
    base = PageOut.model_validate(page)
    return PageDetailOut(
        **base.model_dump(),
        elements=[ElementOut.model_validate(element) for element in elements],
    )


@router.get("", response_model=list[PageOut], summary="Seiten auflisten")
def list_pages(
    db: DBSession,
    _user: EditorUser,
    pagination: Pagination,
    status_filter: ContentStatus | None = Query(None, alias="status"),
    q: str | None = None,
    layout_id: DbId | None = Query(None),
) -> list[Page]:
    limit, offset = pagination
    stmt = select(Page)
    if status_filter is not None:
        stmt = stmt.where(Page.status == status_filter)
    if layout_id is not None:
        stmt = stmt.where(Page.layout_id == layout_id)
    if q:
        pattern = _like_pattern(q.strip())
        stmt = stmt.where(
            or_(
                Page.title.ilike(pattern, escape="\\"),
                Page.slug.ilike(pattern, escape="\\"),
            )
        )
    stmt = stmt.order_by(Page.id.asc()).limit(limit).offset(offset)
    return list(db.scalars(stmt))


@router.post(
    "",
    response_model=PageDetailOut,
    status_code=status.HTTP_201_CREATED,
    summary="Seite anlegen",
)
def create_page(
    payload: PageCreate, db: DBSession, user: EditorUser
) -> PageDetailOut:
    layout = _require_layout(db, payload.layout_id)
    if payload.og_image_id is not None:
        _ensure_media_exists(db, payload.og_image_id)
    slug = _resolve_slug(db, payload.slug)
    published_at = (
        datetime.now(timezone.utc)
        if payload.status == ContentStatus.PUBLISHED
        else None
    )
    page = Page(
        title=payload.title,
        slug=slug,
        layout_id=layout.id,
        status=payload.status,
        meta_title=payload.meta_title,
        meta_description=payload.meta_description,
        og_image_id=payload.og_image_id,
        published_at=published_at,
        updated_by_id=user.id,
    )
    db.add(page)
    _commit_or_conflict(
        db, f"Der Slug '{slug}' wird bereits verwendet."
    )
    db.refresh(page)
    return _to_detail(db, page, layout)


@router.get(
    "/{page_id}", response_model=PageDetailOut, summary="Seite abrufen"
)
def read_page(page_id: DbId, db: DBSession, _user: EditorUser) -> PageDetailOut:
    return _to_detail(db, _get_page_or_404(db, page_id))


@router.patch(
    "/{page_id}", response_model=PageDetailOut, summary="Seite bearbeiten"
)
def update_page(
    page_id: DbId,
    payload: PageUpdate,
    db: DBSession,
    user: EditorUser,
) -> PageDetailOut:
    page = _get_page_or_404(db, page_id)
    data = payload.model_dump(exclude_unset=True)
    target_layout = db.get(Layout, page.layout_id)

    if "layout_id" in data and data["layout_id"] != page.layout_id:
        target_layout = _require_layout(db, data["layout_id"])
        check_layout_switch(db, page, target_layout)

    new_slug = (
        _resolve_slug(db, data["slug"], exclude_page_id=page.id)
        if "slug" in data
        else None
    )

    if "og_image_id" in data and data["og_image_id"] is not None:
        _ensure_media_exists(db, data["og_image_id"])

    # Publish validation runs on the draft -> published transition only. An
    # already published page stays editable even if a referenced entry was
    # unpublished later (delivery omits that element, see PLAN §3.6).
    publishing = (
        "status" in data
        and data["status"] == ContentStatus.PUBLISHED
        and page.status != ContentStatus.PUBLISHED
    )
    if publishing:
        validate_page_for_publish(
            db,
            page,
            target_layout or _require_layout(db, page.layout_id),
        )

    if "title" in data:
        page.title = data["title"]
    if "slug" in data:
        page.slug = new_slug
    if "layout_id" in data:
        page.layout_id = data["layout_id"]
    if "meta_title" in data:
        page.meta_title = data["meta_title"]
    if "meta_description" in data:
        page.meta_description = data["meta_description"]
    if "og_image_id" in data:
        page.og_image_id = data["og_image_id"]
    if "status" in data:
        page.status = data["status"]
        if data["status"] == ContentStatus.PUBLISHED:
            if page.published_at is None:
                page.published_at = datetime.now(timezone.utc)
        else:
            page.published_at = None
    _touch_page(page, user.id)

    _commit_or_conflict(
        db, f"Der Slug '{page.slug}' wird bereits verwendet."
    )
    db.refresh(page)
    return _to_detail(db, page, target_layout)


@router.delete(
    "/{page_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Seite löschen",
)
def delete_page(page_id: DbId, db: DBSession, _user: EditorUser) -> None:
    page = _get_page_or_404(db, page_id)
    db.delete(page)
    _commit_or_conflict(
        db, "Die Seite konnte nicht gelöscht werden."
    )


@router.post(
    "/{page_id}/elements",
    response_model=ElementOut,
    status_code=status.HTTP_201_CREATED,
    summary="Element anlegen",
)
def create_element(
    page_id: DbId,
    payload: ElementCreate,
    db: DBSession,
    user: EditorUser,
) -> PageElement:
    page = _lock_page(db, page_id)
    layout = _require_layout(db, page.layout_id)
    data = validate_element_write(
        db, page, layout, payload.slot_key, payload.kind, payload.data
    )
    element = PageElement(
        page_id=page.id,
        slot_key=payload.slot_key,
        kind=payload.kind,
        data=data,
    )
    try:
        insert_element(db, element, payload.position)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Das Element konnte nicht gespeichert werden.",
        ) from None
    _touch_page(page, user.id)
    _commit_or_conflict(
        db, "Das Element konnte nicht gespeichert werden."
    )
    db.refresh(element)
    return element


@router.patch(
    "/{page_id}/elements/{element_id}",
    response_model=ElementOut,
    summary="Element bearbeiten",
)
def update_element(
    page_id: DbId,
    element_id: DbId,
    payload: ElementUpdate,
    db: DBSession,
    user: EditorUser,
) -> PageElement:
    page = _lock_page(db, page_id)
    element = _get_element_or_404(db, page, element_id)
    layout = _require_layout(db, page.layout_id)
    data = payload.model_dump(exclude_unset=True)

    slot_changed = (
        "slot_key" in data and data["slot_key"] != element.slot_key
    )
    target_slot = (
        data["slot_key"] if "slot_key" in data else element.slot_key
    )

    new_data = None
    if "data" in data:
        new_data = validate_element_write(
            db,
            page,
            layout,
            target_slot,
            element.kind,
            data["data"],
            exclude_element_id=element.id,
        )
    elif slot_changed:
        slot = ensure_slot_kind(layout, target_slot, element.kind)
        if element.kind == ElementKind.COMPONENT:
            ensure_component_allowed(
                slot,
                target_slot,
                element.data if isinstance(element.data, dict) else {},
            )
        ensure_max_elements(
            db, page, slot, target_slot, exclude_element_id=element.id
        )

    # Validate/perform the move first so an invalid position cannot leave a
    # half-applied element data assignment in the session.
    if slot_changed or "position" in data:
        try:
            move_element(db, element, target_slot, data.get("position"))
        except IntegrityError:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Das Element konnte nicht gespeichert werden.",
            ) from None
    if new_data is not None:
        element.data = new_data
    _touch_page(page, user.id)
    _commit_or_conflict(
        db, "Das Element konnte nicht gespeichert werden."
    )
    db.refresh(element)
    return element


@router.delete(
    "/{page_id}/elements/{element_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Element löschen",
)
def delete_page_element(
    page_id: DbId,
    element_id: DbId,
    db: DBSession,
    user: EditorUser,
) -> None:
    page = _lock_page(db, page_id)
    element = _get_element_or_404(db, page, element_id)
    try:
        delete_element(db, element)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Das Element konnte nicht gelöscht werden.",
        ) from None
    _touch_page(page, user.id)
    _commit_or_conflict(
        db, "Das Element konnte nicht gelöscht werden."
    )


@router.post(
    "/{page_id}/elements/reorder",
    response_model=list[ElementOut],
    summary="Elemente im Bereich neu anordnen",
)
def reorder_page_elements(
    page_id: DbId,
    payload: ElementReorder,
    db: DBSession,
    user: EditorUser,
) -> list[PageElement]:
    page = _lock_page(db, page_id)
    layout = _require_layout(db, page.layout_id)
    if get_slot(layout, payload.slot_key) is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"Bereich '{payload.slot_key}' existiert im Layout nicht."
            ),
        )
    try:
        reorder_elements(db, page.id, payload.slot_key, payload.element_ids)
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Die Reihenfolge konnte nicht gespeichert werden.",
        ) from None
    _touch_page(page, user.id)
    _commit_or_conflict(
        db, "Die Reihenfolge konnte nicht gespeichert werden."
    )
    return list(
        db.scalars(
            select(PageElement)
            .where(
                PageElement.page_id == page.id,
                PageElement.slot_key == payload.slot_key,
            )
            .order_by(PageElement.position, PageElement.id)
        )
    )


@router.post(
    "/{page_id}/preview-token",
    response_model=PreviewTokenOut,
    summary="Vorschau-Token für eine Seite erstellen",
)
def create_page_preview_token(
    page_id: DbId, db: DBSession, _user: EditorUser
) -> PreviewTokenOut:
    page = _get_page_or_404(db, page_id)
    token, expires_at = create_preview_token(page.id)
    return PreviewTokenOut(token=token, expires_at=expires_at)
