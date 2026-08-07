"""Thin orchestration wrapper over the audit log repository.

Kept as its own service (rather than inlined everywhere) so every caller
records audit entries the same way, and so audit-log querying (admin review,
SECURITY.md §7) has one place to evolve (e.g. adding request-id enrichment).
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import request_id_var
from app.db.models.audit import AuditLog
from app.repositories.audit_log_repository import AuditLogRepository


class AuditService:
    def __init__(self, session: AsyncSession) -> None:
        self._repo = AuditLogRepository(session)

    def record(
        self,
        *,
        actor_user_id: uuid.UUID | None,
        action: str,
        target_type: str,
        target_id: str | None = None,
        before: dict[str, Any] | None = None,
        after: dict[str, Any] | None = None,
        ip_address: str | None = None,
    ) -> None:
        self._repo.record(
            actor_user_id=actor_user_id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            before=before,
            after=after,
            ip_address=ip_address,
            request_id=request_id_var.get(),
        )

    async def list_recent(self, *, limit: int = 50, offset: int = 0) -> list[AuditLog]:
        return await self._repo.list_recent(limit=limit, offset=offset)
