"""Alerting for Forward Testing (task spec "ALERTS"). No platform-wide
`AlertService` exists yet in this trunk (verified — see DECISIONS.md) so
this is a new, deliberately minimal one scoped to forward-testing: always
-on structured logging + a persisted, queryable `forward_test_alerts` row.
No webhook/email delivery — that's real external infrastructure this phase
doesn't need to add (matches this repo's established pattern of not
building infrastructure a single feature doesn't require, e.g.
DECISIONS.md's "No object storage exists" / "No async job queue exists"
notes elsewhere)."""

from __future__ import annotations

import logging
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.db import forward_test_repository as ft_repo
from app.forward_testing.models import AlertSeverity

logger = logging.getLogger(__name__)


class ForwardTestAlertService:
    async def emit(
        self,
        session: AsyncSession,
        *,
        session_id: uuid.UUID | None,
        severity: AlertSeverity,
        alert_type: str,
        message: str,
        payload: dict | None = None,
    ) -> None:
        log_fn = {
            AlertSeverity.INFO: logger.info,
            AlertSeverity.WARNING: logger.warning,
            AlertSeverity.CRITICAL: logger.error,
        }[severity]
        log_fn(
            "forward_test_alert",
            extra={
                "session_id": str(session_id) if session_id else None,
                "severity": severity.value,
                "alert_type": alert_type,
                # `LogRecord` already owns the attribute name "message" —
                # using it as an `extra` key raises `KeyError` at log time
                # (a real bug caught by this session's own integration
                # tests, not by static analysis).
                "alert_message": message,
            },
        )
        await ft_repo.record_alert(
            session,
            session_id=session_id,
            severity=severity.value,
            alert_type=alert_type,
            message=message,
            payload=payload,
        )
