"""Alerting abstraction (task spec §"ALERTING"/"CRITICAL ALERTS").

Dashboard alerts (persisted to `alert_events`) are always on and require no
configuration. The webhook adapter (Telegram/Discord) is optional, off by
default, and best-effort — a failed/slow webhook delivery never raises back
into the caller that triggered the alert (an alert about a DB outage must not
itself fail because the DB is down; a slow webhook must not block a request).
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections import deque
from enum import Enum

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.logging import get_logger
from app.db.models import AlertEvent

logger = get_logger(__name__)

_WEBHOOK_TIMEOUT_SECONDS = 5.0


class AlertSeverity(str, Enum):
    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


class AlertService:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        webhook_url: str = "",
        webhook_provider: str = "none",
        recent_limit: int = 200,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._webhook_url = webhook_url
        self._webhook_provider = webhook_provider
        self._http_client = http_client
        self._recent: deque[dict] = deque(maxlen=recent_limit)

    @property
    def webhook_enabled(self) -> bool:
        return bool(self._webhook_url) and self._webhook_provider in ("telegram", "discord")

    def recent(self, limit: int = 50) -> list[dict]:
        return list(self._recent)[-limit:]

    async def emit(
        self,
        *,
        severity: AlertSeverity,
        code: str,
        message: str,
        context: dict | None = None,
    ) -> None:
        context = context or {}
        record = {
            "id": str(uuid.uuid4()),
            "created_at": dt.datetime.now(dt.UTC).isoformat(),
            "severity": severity.value,
            "code": code,
            "message": message,
            "context": context,
        }
        self._recent.append(record)
        logger.warning(
            "alert_emitted", severity=severity.value, code=code, message=message, **context
        )

        delivered_webhook = False
        if self.webhook_enabled:
            delivered_webhook = await self._deliver_webhook(severity, code, message)

        if self._session_factory is not None:
            try:
                async with self._session_factory() as session:
                    session.add(
                        AlertEvent(
                            severity=severity.value,
                            code=code,
                            message=message,
                            context=context,
                            delivered_webhook=delivered_webhook,
                        )
                    )
                    await session.commit()
            except Exception as exc:  # noqa: BLE001 - alerting must never crash the caller
                logger.error("alert_persist_failed", error=str(exc), code=code)

    async def _deliver_webhook(self, severity: AlertSeverity, code: str, message: str) -> bool:
        text = f"[{severity.value}] {code}: {message}"
        try:
            payload = (
                {"content": text}
                if self._webhook_provider == "discord"
                else {"text": text}  # telegram-compatible generic bot API shape
            )
            client = self._http_client
            if client is not None:
                resp = await client.post(
                    self._webhook_url, json=payload, timeout=_WEBHOOK_TIMEOUT_SECONDS
                )
            else:
                async with httpx.AsyncClient(timeout=_WEBHOOK_TIMEOUT_SECONDS) as c:
                    resp = await c.post(self._webhook_url, json=payload)
            return resp.status_code < 400
        except Exception as exc:  # noqa: BLE001 - never let a webhook failure propagate
            logger.error("alert_webhook_failed", error=str(exc), code=code)
            return False
