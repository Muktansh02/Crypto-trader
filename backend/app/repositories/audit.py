from __future__ import annotations

import uuid

from sqlalchemy import select

from app.db.models.audit import AuditLog
from app.db.session import retry_on_transient_db_error
from app.repositories.base import BaseRepository


class AuditLogRepository(BaseRepository[AuditLog]):
    model = AuditLog

    @retry_on_transient_db_error()
    async def list_for_target(self, target_type: str, target_id: uuid.UUID) -> list[AuditLog]:
        stmt = (
            select(AuditLog)
            .where(AuditLog.target_type == target_type, AuditLog.target_id == target_id)
            .order_by(AuditLog.created_at.desc())
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())
