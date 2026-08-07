from __future__ import annotations

import uuid

from pydantic import EmailStr, Field, field_validator

from app.domain.schemas.common import IDTimestampMixin, ORMModel


class UserCreate(ORMModel):
    """Input for user registration. `password` is plaintext here only long
    enough to be hashed by `app.core.security.hash_password` in the service
    layer — it is never persisted or logged as-is (SECURITY.md §2/§3).
    """

    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str | None = Field(default=None, max_length=255)

    @field_validator("email")
    @classmethod
    def _normalize_email(cls, value: str) -> str:
        return value.lower()


class UserRead(IDTimestampMixin, ORMModel):
    """Never includes `password_hash` or `mfa_secret_encrypted` — those
    never leave the service layer (SECURITY.md §2)."""

    email: str
    full_name: str | None
    is_active: bool
    mfa_enabled: bool


class RoleRead(ORMModel):
    id: uuid.UUID
    name: str
    description: str | None


class DashboardPreferenceCreate(ORMModel):
    theme: str = Field(default="system", max_length=20)
    timezone: str = Field(default="UTC", max_length=64)
    layout: dict = Field(default_factory=dict)
    widgets: dict | None = None


class DashboardPreferenceRead(IDTimestampMixin, ORMModel):
    user_id: uuid.UUID
    theme: str
    timezone: str
    layout: dict
    widgets: dict | None
