from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import Field

from app.db.models.enums import NotificationChannel, NotificationStatus
from app.domain.schemas.common import IDTimestampMixin, ORMModel


class NotificationCreate(ORMModel):
    channel: NotificationChannel
    event_type: str = Field(min_length=1, max_length=100)
    payload: dict = Field(default_factory=dict)


class NotificationRead(IDTimestampMixin, ORMModel):
    user_id: uuid.UUID
    channel: NotificationChannel
    event_type: str
    payload: dict
    status: NotificationStatus
    delivered_at: datetime | None
    error_message: str | None
