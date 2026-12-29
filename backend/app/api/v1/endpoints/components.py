"""Component ("Blöcke") endpoints (admin writes, editor reads)."""
from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.deps import AdminUser, DBSession, DbId, EditorUser, Pagination
from app.enums import ElementKind
from app.models import Component, PageElement
from app.schemas.component import ComponentCreate, ComponentOut, ComponentUpdate
from app.services.fields import validate_field_definitions
from app.services.references import component_references, format_reference_error
from app.services.schema_rules import check_component_schema_update

router = APIRouter(prefix="/components", tags=["Components"])


def get_component_or_404(db: DBSession, component_id: int) -> Component:
    component = db.get(Component, component_id)
    if component is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Block mit der ID {component_id} wurde nicht gefunden.",
        )
    return component


def _usage_count(db: DBSession, component_id: int) -> int:
    return db.scalar(
        select(func.count(PageElement.id)).where(
            PageElement.kind == ElementKind.COMPONENT,
            PageElement.data["component_id"].as_string() == str(component_id),
        )
    ) or 0


def _to_out(db: DBSession, component: Component) -> ComponentOut:
    return ComponentOut(
        id=component.id,
        key=component.key,
        name=component.name,
        description=component.description,
        icon=component.icon,
        fields=component.fields or [],
        usage_count=_usage_count(db, component.id),
        created_at=component.created_at,
        updated_at=component.updated_at,
    )


@router.get("", response_model=list[ComponentOut], summary="Blöcke auflisten")
def list_components(
    db: DBSession, _user: EditorUser, pagination: Pagination
) -> list[ComponentOut]:
    limit, offset = pagination
    elements = (
        select(
            PageElement.data["component_id"].as_string().label("component_id"),
            PageElement.id.label("element_id"),
        )
        .where(PageElement.kind == ElementKind.COMPONENT)
        .subquery()
    )
    counts = dict(
        db.execute(
            select(elements.c.component_id, func.count(elements.c.element_id)).group_by(
                elements.c.component_id
            )
        ).all()
    )
    components = db.scalars(
        select(Component).order_by(Component.id).limit(limit).offset(offset)
    ).all()
    return [
        ComponentOut(
            id=component.id,
            key=component.key,
            name=component.name,
            description=component.description,
            icon=component.icon,
            fields=component.fields or [],
            usage_count=counts.get(str(component.id), 0),
            created_at=component.created_at,
            updated_at=component.updated_at,
        )
        for component in components
    ]


@router.post(
    "",
    response_model=ComponentOut,
    status_code=status.HTTP_201_CREATED,
    summary="Block anlegen (Admin)",
)
def create_component(
    payload: ComponentCreate, db: DBSession, _user: AdminUser
) -> ComponentOut:
    if db.scalar(select(Component).where(Component.key == payload.key)) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Es existiert bereits ein Block mit dem Key '{payload.key}'.",
        )
    fields = validate_field_definitions(payload.fields, db)

    component = Component(
        key=payload.key,
        name=payload.name,
        description=payload.description,
        icon=payload.icon,
        fields=fields,
    )
    db.add(component)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Es existiert bereits ein Block mit dem Key '{payload.key}'.",
        ) from None
    db.refresh(component)
    return _to_out(db, component)


@router.get("/{component_id}", response_model=ComponentOut, summary="Block abrufen")
def read_component(
    component_id: DbId, db: DBSession, _user: EditorUser
) -> ComponentOut:
    return _to_out(db, get_component_or_404(db, component_id))


@router.patch(
    "/{component_id}",
    response_model=ComponentOut,
    summary="Block bearbeiten (Admin)",
)
def update_component(
    component_id: DbId, payload: ComponentUpdate, db: DBSession, _user: AdminUser
) -> ComponentOut:
    component = get_component_or_404(db, component_id)
    data = payload.model_dump(exclude_unset=True)

    if "key" in data and data["key"] != component.key:
        other = db.scalar(
            select(Component).where(
                Component.key == data["key"], Component.id != component.id
            )
        )
        if other is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Es existiert bereits ein Block mit dem Key '{data['key']}'.",
            )

    new_fields = component.fields if isinstance(component.fields, list) else []
    fields_provided = "fields" in data and data["fields"] is not None
    if fields_provided:
        new_fields = validate_field_definitions(data["fields"], db)
        check_component_schema_update(db, component, new_fields)

    if "key" in data:
        component.key = data["key"]
    if "name" in data:
        component.name = data["name"]
    if "description" in data:
        component.description = data["description"]
    if "icon" in data:
        component.icon = data["icon"]
    if fields_provided:
        component.fields = new_fields
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Der Block konnte nicht gespeichert werden. Bitte prüfe Key und Referenzen.",
        ) from None
    db.refresh(component)
    return _to_out(db, component)


@router.delete(
    "/{component_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Block löschen (Admin)",
)
def delete_component(
    component_id: DbId, db: DBSession, _user: AdminUser
) -> None:
    component = get_component_or_404(db, component_id)
    references = component_references(db, component.id)
    if references:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=format_reference_error("Der Block", references),
        )
    db.delete(component)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Der Block kann nicht gelöscht werden, da noch Referenzen existieren.",
        ) from None
