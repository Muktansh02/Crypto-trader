from __future__ import annotations

import uuid

from pydantic import Field

from app.domain.schemas.common import IDCreatedAtMixin, ORMModel


class AuditLogCreate(ORMModel):
    actor_user_id: uuid.UUID | None = None
    action: str = Field(min_length=1, max_length=100)
    target_type: str = Field(min_length=1, max_length=100)
    target_id: uuid.UUID | None = None
    before: dict | None = None
    after: dict | None = None
    ip_address: str | None = None


class AuditLogRead(IDCreatedAtMixin, ORMModel):
    actor_user_id: uuid.UUID | None
    action: str
    target_type: str
    target_id: uuid.UUID | None
    before: dict | None
    after: dict | None
    ip_address: str | None
