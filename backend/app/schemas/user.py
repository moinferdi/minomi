"""User schemas (CMS users: admins & editors)."""
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator

from app.enums import Role


class UserBase(BaseModel):
    email: EmailStr = Field(..., description="E-Mail-Adresse (einzigartig)")
    name: str = Field(..., min_length=1, max_length=255, description="Anzeigename")
    role: Role = Field(Role.EDITOR, description="Rolle: „admin“ oder „editor“")


class UserCreate(UserBase):
    password: str = Field(
        ...,
        min_length=8,
        max_length=72,
        description="Passwort im Klartext – wird ausschließlich gehasht gespeichert",
    )
    is_active: bool = Field(
        True, description="Konto sofort aktiviert (Standard: true)"
    )


class UserUpdate(BaseModel):
    """Partial update: omitted fields stay unchanged, explicit null is rejected
    for fields that cannot be null in the database."""

    email: EmailStr | None = None
    name: str | None = Field(None, min_length=1, max_length=255)
    role: Role | None = None
    password: str | None = Field(None, min_length=8, max_length=72)
    is_active: bool | None = Field(None, description="Nutzer aktiviert/deaktiviert")

    @model_validator(mode="after")
    def _reject_null_for_required_columns(self) -> "UserUpdate":
        for field in self.model_fields_set:
            if field in {"email", "name", "role", "password", "is_active"} and getattr(self, field) is None:
                raise ValueError(f"Das Feld '{field}' darf nicht null sein.")
        return self


class UserSummary(BaseModel):
    """Compact user representation for nesting."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str


class UserOut(UserBase):
    """User response – never contains the password (not even the hash)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    is_active: bool
    created_at: datetime
    updated_at: datetime
