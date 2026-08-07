"""Request/response schemas for the User Profile API."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.common import ORMModel


class UserProfileResponse(ORMModel):
    id: uuid.UUID
    email: str
    first_name: str | None
    last_name: str | None
    timezone: str
    currency_preference: str
    theme_preference: str
    status: str
    roles: list[str]
    mfa_enabled: bool
    email_verified_at: datetime | None
    created_at: datetime
    updated_at: datetime


class UserProfileUpdateRequest(BaseModel):
    first_name: str | None = Field(default=None, max_length=100)
    last_name: str | None = Field(default=None, max_length=100)
    timezone: str | None = Field(default=None, max_length=64)
    currency_preference: str | None = Field(default=None, max_length=8)
    theme_preference: str | None = Field(default=None, pattern="^(light|dark|system)$")
