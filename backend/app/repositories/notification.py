from __future__ import annotations

import uuid

from sqlalchemy import select

from app.db.models.enums import NotificationStatus
from app.db.models.notification import Notification
from app.db.session import retry_on_transient_db_error
from app.repositories.base import BaseRepository


class NotificationRepository(BaseRepository[Notification]):
    model = Notification

    @retry_on_transient_db_error()
    async def list_pending(self, limit: int = 100) -> list[Notification]:
        stmt = (
            select(Notification)
            .where(Notification.status == NotificationStatus.PENDING)
            .order_by(Notification.created_at)
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    @retry_on_transient_db_error()
    async def list_for_user(self, user_id: uuid.UUID, limit: int = 50) -> list[Notification]:
        stmt = (
            select(Notification)
            .where(Notification.user_id == user_id)
            .order_by(Notification.created_at.desc())
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())
