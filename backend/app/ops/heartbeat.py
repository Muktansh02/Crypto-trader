"""Heartbeat persistence (task spec §"HEARTBEAT").

`HeartbeatRecorder.record` writes one durable row per beat and prunes older
rows for the same `bot_id` beyond `retention_max_rows` — cheap enough to call
on every heartbeat tick without the table growing unbounded (task spec
§"RETENTION": "Implement configurable retention for ... metrics.").
"""

from __future__ import annotations

import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.logging import get_logger
from app.db.models import SystemHeartbeat

logger = get_logger(__name__)


@dataclass(frozen=True)
class HeartbeatSnapshot:
    bot_id: str
    version: str
    status: str
    last_processed_event: str | None = None
    details: dict = field(default_factory=dict)
    process_id: int = field(default_factory=os.getpid)


class HeartbeatRecorder:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        retention_max_rows: int = 500,
    ) -> None:
        self._session_factory = session_factory
        self._retention_max_rows = retention_max_rows

    async def record(self, snapshot: HeartbeatSnapshot) -> None:
        async with self._session_factory() as session:
            session.add(
                SystemHeartbeat(
                    bot_id=snapshot.bot_id,
                    process_id=snapshot.process_id,
                    version=snapshot.version,
                    status=snapshot.status,
                    last_processed_event=snapshot.last_processed_event,
                    details=snapshot.details,
                )
            )
            await session.commit()
            await self._prune(session, snapshot.bot_id)

    async def _prune(self, session: AsyncSession, bot_id: str) -> None:
        result = await session.execute(
            select(SystemHeartbeat.id)
            .where(SystemHeartbeat.bot_id == bot_id)
            .order_by(SystemHeartbeat.recorded_at.desc())
            .offset(self._retention_max_rows)
        )
        stale_ids = [row[0] for row in result.all()]
        if stale_ids:
            await session.execute(delete(SystemHeartbeat).where(SystemHeartbeat.id.in_(stale_ids)))
            await session.commit()

    async def latest(self, bot_id: str) -> SystemHeartbeat | None:
        async with self._session_factory() as session:
            result = await session.execute(
                select(SystemHeartbeat)
                .where(SystemHeartbeat.bot_id == bot_id)
                .order_by(SystemHeartbeat.recorded_at.desc())
                .limit(1)
            )
            return result.scalar_one_or_none()


CollectSnapshot = Callable[[], Awaitable[HeartbeatSnapshot]]


async def heartbeat_loop(
    recorder: HeartbeatRecorder,
    collect_snapshot: CollectSnapshot,
    *,
    interval_seconds: float,
    sleep_fn: Callable[[float], Awaitable[None]],
) -> None:
    """Runs forever, recording one heartbeat every `interval_seconds`.

    Deliberately does **not** swallow exceptions from `collect_snapshot`/
    `recorder.record` — a failed tick is exactly the "processing loop
    stalls/crashes" condition `app/ops/watchdog.py::Watchdog` exists to
    supervise (restart-with-backoff, then escalate to HALTED + alert if
    restarts exceed budget). Catching errors here would make the watchdog
    supervise a loop that can never actually fail, which defeats the point
    of having one — see `docs/operations-runbook.md` "Watchdog".
    """
    while True:
        snapshot = await collect_snapshot()
        await recorder.record(snapshot)
        await sleep_fn(interval_seconds)
