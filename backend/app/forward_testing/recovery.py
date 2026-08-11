"""Crash/restart recovery (task spec "STOP SESSION" / testing scenario
"Recover session after restart" / "CRITICAL RECOVERY TEST": "Simulate:
worker crash -> restart -> state recovery. Verify: no duplicate trade, no
lost position, no corrupted balance.").

The one genuine gap `TradingOrchestrator`'s in-process-only bot registry
has (`docs/autonomous-demo.md` §16) — a forward-test session's config
snapshot, decision journal, and reconciliation/metrics history are all
DB-backed, so on restart this module simply reconstructs a fresh
`ForwardTestRunner` from the persisted, immutable `config_snapshot` and
reattaches its background loops. Portfolio state itself was never at risk
— `demo_repository.py`'s tables are the sole source of truth and are
untouched by a process restart; only the in-process asyncio loops need
reattaching.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI

from app.db import forward_test_repository as ft_repo
from app.db.models import User
from app.forward_testing.alerts import ForwardTestAlertService
from app.forward_testing.factory import build_runner
from app.forward_testing.models import (
    AlertSeverity,
    ForwardTestSessionConfig,
    ForwardTestSessionStatus,
)
from app.forward_testing.runner import ForwardTestRunner

logger = logging.getLogger(__name__)

_RECOVERABLE_STATUSES = (
    ForwardTestSessionStatus.RUNNING.value,
    ForwardTestSessionStatus.PAUSED.value,
)


async def recover_sessions(app: FastAPI) -> None:
    session_factory = app.state.session_factory
    async with session_factory() as session:
        rows = await ft_repo.list_sessions_by_status(session, _RECOVERABLE_STATUSES)
        # Snapshot everything we need while the session (and its lazy
        # relationships) are still attached, before closing it below.
        recoverable = [
            (row.id, row.user_id, row.demo_account_id, row.status, row.config_snapshot)
            for row in rows
        ]
        users_by_id = {}
        from sqlalchemy import select

        if recoverable:
            user_ids = {r[1] for r in recoverable}
            result = await session.execute(select(User).where(User.id.in_(user_ids)))
            users_by_id = {u.id: u for u in result.scalars().all()}

    recovered = 0
    for session_id, user_id, demo_account_id, status, config_snapshot in recoverable:
        owner = users_by_id.get(user_id)
        if owner is None or not config_snapshot:
            logger.warning(
                "forward_test_recovery_skipped",
                extra={"session_id": str(session_id), "reason": "missing owner or config snapshot"},
            )
            continue
        try:
            config = ForwardTestSessionConfig.model_validate(config_snapshot)
            runner: ForwardTestRunner = build_runner(
                app,
                session_id=session_id,
                config=config,
                owner=owner,
                demo_account_id=demo_account_id,
            )
            runner.health.status = (
                ForwardTestSessionStatus.PAUSED
                if status == ForwardTestSessionStatus.PAUSED.value
                else ForwardTestSessionStatus.CREATED
            )
            if status == ForwardTestSessionStatus.RUNNING.value:
                await runner.resume()  # CREATED -> RUNNING, reattaches loops
            else:
                await runner._attach_loops()  # noqa: SLF001 - stay PAUSED, still collect data
            app.state.forward_test_registry[str(session_id)] = runner
            recovered += 1
            async with session_factory() as evidence_session:
                await ForwardTestAlertService().emit(
                    evidence_session,
                    session_id=session_id,
                    severity=AlertSeverity.INFO,
                    alert_type="session_recovered",
                    message="Session state recovered after process restart — no reset performed.",
                )
                await evidence_session.commit()
            logger.info(
                "forward_test_session_recovered",
                extra={"session_id": str(session_id), "status": status},
            )
        except Exception:  # noqa: BLE001 - one bad session must not block the others
            logger.error(
                "forward_test_session_recovery_failed",
                extra={"session_id": str(session_id)},
                exc_info=True,
            )

    if recoverable:
        logger.info(
            "forward_test_recovery_complete",
            extra={"found": len(recoverable), "recovered": recovered},
        )
