"""Request/response schemas for the Admin foundation API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel

from app.schemas.common import ORMModel


class AdminUserResponse(ORMModel):
    id: uuid.UUID
    email: str
    status: str
    roles: list[str]
    created_at: datetime
    last_login_at: datetime | None


class UserStatusUpdateRequest(BaseModel):
    status: str


class RoleAssignmentRequest(BaseModel):
    role_name: str


class AuditLogEntryResponse(ORMModel):
    id: uuid.UUID
    actor_user_id: uuid.UUID | None
    action: str
    target_type: str
    target_id: str | None
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    created_at: datetime
