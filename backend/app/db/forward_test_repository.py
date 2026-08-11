"""Persistence for Phase 11 (Forward Testing / Paper Trading). Kept
separate from `app/db/demo_repository.py` per CLAUDE.md: "prefer a new
module over overloading an existing one with unrelated responsibility" —
this module owns `forward_test_*`/`readiness_evidence` rows only; portfolio
state itself (cash/positions/fills) stays entirely in `demo_repository.py`'s
tables, since a forward-test session trades through its own `demo_accounts`
row like any other bot.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    ForwardTestAlert,
    ForwardTestDecision,
    ForwardTestMarketDataEvent,
    ForwardTestMetricsSnapshot,
    ForwardTestReconciliationRun,
    ForwardTestSession,
    ReadinessEvidence,
)

# --- Sessions --------------------------------------------------------------


async def create_session(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    demo_account_id: uuid.UUID,
    name: str,
    strategy_ids: list[str],
    strategy_version: str,
    markets: list[str],
    timeframes: list[str],
    use_forecast: bool,
    forecast_model_id: str | None,
    use_ai_advisory: bool,
    llm_model: str | None,
    llm_prompt_version: str | None,
    risk_configuration_version: int,
    risk_configuration_snapshot: dict,
    starting_capital: Decimal,
    baseline_backtest_id: uuid.UUID | None = None,
    created_by: str = "system",
) -> ForwardTestSession:
    row = ForwardTestSession(
        id=uuid.uuid4(),
        user_id=user_id,
        demo_account_id=demo_account_id,
        name=name,
        status="CREATED",
        strategy_ids=strategy_ids,
        strategy_version=strategy_version,
        markets=markets,
        timeframes=timeframes,
        use_forecast=use_forecast,
        forecast_model_id=forecast_model_id,
        forecast_version=None,
        use_ai_advisory=use_ai_advisory,
        llm_model=llm_model,
        llm_prompt_version=llm_prompt_version,
        risk_configuration_version=risk_configuration_version,
        risk_configuration_snapshot=risk_configuration_snapshot,
        starting_capital=starting_capital,
        config_snapshot={},
        baseline_backtest_id=baseline_backtest_id,
        drift_state="NORMAL",
        reconciliation_state="NORMAL",
        created_by=created_by,
    )
    session.add(row)
    await session.flush()
    return row


async def get_session(session: AsyncSession, session_id: uuid.UUID) -> ForwardTestSession | None:
    result = await session.execute(
        select(ForwardTestSession).where(ForwardTestSession.id == session_id)
    )
    return result.scalar_one_or_none()


async def list_sessions(
    session: AsyncSession, *, user_id: uuid.UUID | None = None, status: str | None = None
) -> list[ForwardTestSession]:
    stmt = select(ForwardTestSession).order_by(ForwardTestSession.created_at.desc())
    if user_id is not None:
        stmt = stmt.where(ForwardTestSession.user_id == user_id)
    if status is not None:
        stmt = stmt.where(ForwardTestSession.status == status)
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def list_sessions_by_status(
    session: AsyncSession, statuses: tuple[str, ...]
) -> list[ForwardTestSession]:
    result = await session.execute(
        select(ForwardTestSession).where(ForwardTestSession.status.in_(statuses))
    )
    return list(result.scalars().all())


async def update_session_status(
    session: AsyncSession,
    row: ForwardTestSession,
    *,
    status: str,
    stop_reason: str | None = None,
) -> ForwardTestSession:
    row.status = status
    if stop_reason is not None:
        row.stop_reason = stop_reason
    if status == "RUNNING" and row.start_time is None:
        row.start_time = dt.datetime.now(dt.UTC)
    if status in ("STOPPED", "COMPLETED", "FAILED"):
        row.end_time = dt.datetime.now(dt.UTC)
    await session.flush()
    return row


async def set_config_snapshot(
    session: AsyncSession,
    row: ForwardTestSession,
    *,
    config_snapshot: dict,
    git_commit: str | None,
    forecast_version: str | None,
) -> ForwardTestSession:
    """Called exactly once, the first time a session transitions to
    RUNNING (task spec "EXPERIMENT IMMUTABILITY" / "CONFIGURATION
    SNAPSHOT") — never overwritten afterward."""
    if not row.config_snapshot:
        row.config_snapshot = config_snapshot
        row.git_commit = git_commit
        row.forecast_version = forecast_version
        await session.flush()
    return row


async def set_drift_state(session: AsyncSession, row: ForwardTestSession, *, state: str) -> None:
    row.drift_state = state
    await session.flush()


async def set_reconciliation_state(
    session: AsyncSession, row: ForwardTestSession, *, state: str
) -> None:
    row.reconciliation_state = state
    await session.flush()


# --- Decisions ---------------------------------------------------------


async def record_decision(
    session: AsyncSession,
    *,
    session_id: uuid.UUID,
    decision_id: str,
    market: str,
    timeframe: str | None,
    strategy_id: str,
    strategy_version: str,
    outcome: str,
    reason: str,
    decision_at: dt.datetime,
    regime: str | None = None,
    forecast_direction: str | None = None,
    forecast_confidence: float | None = None,
    forecast_model_version: str | None = None,
    llm_stance: str | None = None,
    llm_model: str | None = None,
    risk_status: str | None = None,
    order_id: str | None = None,
    market_observation_at: dt.datetime | None = None,
    order_at: dt.datetime | None = None,
    fill_at: dt.datetime | None = None,
    execution_latency_ms: float | None = None,
    evidence: dict | None = None,
) -> ForwardTestDecision:
    row = ForwardTestDecision(
        id=uuid.uuid4(),
        session_id=session_id,
        decision_id=decision_id,
        market=market,
        timeframe=timeframe,
        strategy_id=strategy_id,
        strategy_version=strategy_version,
        outcome=outcome,
        reason=reason,
        regime=regime,
        forecast_direction=forecast_direction,
        forecast_confidence=forecast_confidence,
        forecast_model_version=forecast_model_version,
        llm_stance=llm_stance,
        llm_model=llm_model,
        risk_status=risk_status,
        order_id=order_id,
        market_observation_at=market_observation_at,
        decision_at=decision_at,
        order_at=order_at,
        fill_at=fill_at,
        execution_latency_ms=execution_latency_ms,
        evidence=evidence or {},
    )
    session.add(row)
    await session.flush()
    return row


async def list_decisions(
    session: AsyncSession,
    *,
    session_id: uuid.UUID,
    outcome: str | None = None,
    since: dt.datetime | None = None,
    limit: int = 500,
) -> list[ForwardTestDecision]:
    stmt = (
        select(ForwardTestDecision)
        .where(ForwardTestDecision.session_id == session_id)
        .order_by(ForwardTestDecision.decision_at.desc())
        .limit(limit)
    )
    if outcome is not None:
        stmt = stmt.where(ForwardTestDecision.outcome == outcome)
    if since is not None:
        stmt = stmt.where(ForwardTestDecision.decision_at >= since)
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def count_decisions_by_outcome(
    session: AsyncSession, *, session_id: uuid.UUID, since: dt.datetime | None = None
) -> dict[str, int]:
    decisions = await list_decisions(session, session_id=session_id, since=since, limit=100_000)
    counts: dict[str, int] = {}
    for d in decisions:
        counts[d.outcome] = counts.get(d.outcome, 0) + 1
    return counts


# --- Metrics snapshots ---------------------------------------------------


async def save_metrics_snapshot(
    session: AsyncSession,
    *,
    session_id: uuid.UUID,
    window: str,
    scope_type: str,
    scope_value: str | None,
    sample_size: int,
    insufficient_sample: bool,
    metrics: dict,
) -> ForwardTestMetricsSnapshot:
    row = ForwardTestMetricsSnapshot(
        id=uuid.uuid4(),
        session_id=session_id,
        window=window,
        scope_type=scope_type,
        scope_value=scope_value,
        sample_size=sample_size,
        insufficient_sample=insufficient_sample,
        metrics=metrics,
    )
    session.add(row)
    await session.flush()
    return row


async def latest_metrics_snapshots(
    session: AsyncSession, *, session_id: uuid.UUID
) -> list[ForwardTestMetricsSnapshot]:
    """One row per distinct (window, scope_type, scope_value) — the most
    recently computed snapshot for each, not full history."""
    result = await session.execute(
        select(ForwardTestMetricsSnapshot)
        .where(ForwardTestMetricsSnapshot.session_id == session_id)
        .order_by(ForwardTestMetricsSnapshot.computed_at.desc())
    )
    rows = list(result.scalars().all())
    seen: set[tuple[str, str, str | None]] = set()
    latest: list[ForwardTestMetricsSnapshot] = []
    for row in rows:
        key = (row.window, row.scope_type, row.scope_value)
        if key in seen:
            continue
        seen.add(key)
        latest.append(row)
    return latest


# --- Reconciliation -------------------------------------------------------


async def record_reconciliation_run(
    session: AsyncSession,
    *,
    session_id: uuid.UUID,
    status: str,
    mismatches: list,
    detail: dict,
) -> ForwardTestReconciliationRun:
    row = ForwardTestReconciliationRun(
        id=uuid.uuid4(),
        session_id=session_id,
        status=status,
        mismatches=mismatches,
        detail=detail,
    )
    session.add(row)
    await session.flush()
    return row


async def list_reconciliation_runs(
    session: AsyncSession, *, session_id: uuid.UUID, limit: int = 100
) -> list[ForwardTestReconciliationRun]:
    result = await session.execute(
        select(ForwardTestReconciliationRun)
        .where(ForwardTestReconciliationRun.session_id == session_id)
        .order_by(ForwardTestReconciliationRun.run_at.desc())
        .limit(limit)
    )
    return list(result.scalars().all())


# --- Market data events ----------------------------------------------------


async def record_market_data_event(
    session: AsyncSession,
    *,
    session_id: uuid.UUID,
    event_type: str,
    symbol: str | None,
    detail: dict | None = None,
) -> None:
    session.add(
        ForwardTestMarketDataEvent(
            id=uuid.uuid4(),
            session_id=session_id,
            event_type=event_type,
            symbol=symbol,
            detail=detail or {},
        )
    )
    await session.flush()


async def list_market_data_events(
    session: AsyncSession, *, session_id: uuid.UUID, limit: int = 200
) -> list[ForwardTestMarketDataEvent]:
    result = await session.execute(
        select(ForwardTestMarketDataEvent)
        .where(ForwardTestMarketDataEvent.session_id == session_id)
        .order_by(ForwardTestMarketDataEvent.time.desc())
        .limit(limit)
    )
    return list(result.scalars().all())


# --- Alerts ----------------------------------------------------------------


async def record_alert(
    session: AsyncSession,
    *,
    session_id: uuid.UUID | None,
    severity: str,
    alert_type: str,
    message: str,
    payload: dict | None = None,
) -> ForwardTestAlert:
    row = ForwardTestAlert(
        id=uuid.uuid4(),
        session_id=session_id,
        severity=severity,
        alert_type=alert_type,
        message=message,
        payload=payload or {},
    )
    session.add(row)
    await session.flush()
    return row


async def list_alerts(
    session: AsyncSession, *, session_id: uuid.UUID | None = None, limit: int = 200
) -> list[ForwardTestAlert]:
    stmt = select(ForwardTestAlert).order_by(ForwardTestAlert.created_at.desc()).limit(limit)
    if session_id is not None:
        stmt = stmt.where(ForwardTestAlert.session_id == session_id)
    result = await session.execute(stmt)
    return list(result.scalars().all())


# --- Readiness evidence ------------------------------------------------


async def upsert_readiness_evidence(
    session: AsyncSession,
    *,
    subject_type: str,
    subject_id: uuid.UUID,
    gate_id: str,
    status: str,
    source: str,
    source_id: str,
    configuration_version: str | None,
    calculation_method: str,
    detail: dict,
) -> ReadinessEvidence:
    row = ReadinessEvidence(
        id=uuid.uuid4(),
        subject_type=subject_type,
        subject_id=subject_id,
        gate_id=gate_id,
        status=status,
        source=source,
        source_id=source_id,
        configuration_version=configuration_version,
        calculation_method=calculation_method,
        detail=detail,
    )
    session.add(row)
    await session.flush()
    return row


async def latest_readiness_evidence(
    session: AsyncSession, *, subject_type: str, subject_id: uuid.UUID
) -> list[ReadinessEvidence]:
    result = await session.execute(
        select(ReadinessEvidence)
        .where(
            ReadinessEvidence.subject_type == subject_type,
            ReadinessEvidence.subject_id == subject_id,
        )
        .order_by(ReadinessEvidence.evaluated_at.desc())
    )
    rows = list(result.scalars().all())
    seen: set[str] = set()
    latest: list[ReadinessEvidence] = []
    for row in rows:
        if row.gate_id in seen:
            continue
        seen.add(row.gate_id)
        latest.append(row)
    return latest
