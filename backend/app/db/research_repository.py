"""Persistence for Phase 11 (Quantitative Research & Evaluation
Laboratory) domain models. Kept separate from `app/db/demo_repository.py`
per `CLAUDE.md`: "prefer a new module over overloading an existing one with
unrelated responsibility." Follows `demo_repository.py`'s established
conventions exactly: free async functions (not a repository class), plain
`uuid.uuid4()` primary keys, `session.add`/explicit `session.flush()`,
caller controls the transaction boundary (commit)."""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    DatasetVersion,
    Experiment,
    ExperimentArtifact,
    ExperimentEquityPoint,
    ExperimentMetric,
    ExperimentRun,
    ExperimentTrade,
    ExperimentWarning,
    StrategyCandidate,
)


def _utcnow() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


# --- Dataset versions -------------------------------------------------------


async def create_dataset_version(
    session: AsyncSession,
    *,
    version: str,
    exchange: str,
    symbol: str,
    interval: str,
    start_time: dt.datetime,
    end_time: dt.datetime,
    candle_count: int,
    coverage_pct: Decimal,
    gap_count: int,
    duplicate_count: int,
    source: str = "",
    cleaning_method: str = "none",
    timezone: str = "UTC",
) -> DatasetVersion:
    existing = await session.execute(
        select(DatasetVersion).where(DatasetVersion.version == version)
    )
    row = existing.scalar_one_or_none()
    if row is not None:
        return row
    row = DatasetVersion(
        id=uuid.uuid4(),
        version=version,
        exchange=exchange,
        symbol=symbol,
        interval=interval,
        start_time=start_time,
        end_time=end_time,
        candle_count=candle_count,
        coverage_pct=coverage_pct,
        gap_count=gap_count,
        duplicate_count=duplicate_count,
        source=source,
        cleaning_method=cleaning_method,
        timezone=timezone,
    )
    session.add(row)
    return row


# --- Experiments -------------------------------------------------------------


async def create_experiment(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    experiment_id: str,
    name: str,
    description: str,
    tags: list[str],
    config: dict,
    config_fingerprint: str,
    dataset_version_id: uuid.UUID | None,
    git_commit: str | None,
    software_version: str,
    strategy_id: str | None = None,
) -> Experiment:
    row = Experiment(
        id=uuid.uuid4(),
        experiment_id=experiment_id,
        user_id=user_id,
        name=name,
        description=description,
        tags=tags,
        config=config,
        config_fingerprint=config_fingerprint,
        dataset_version_id=dataset_version_id,
        status="RUNNING",
        git_commit=git_commit,
        software_version=software_version,
        strategy_id=strategy_id,
        started_at=_utcnow(),
    )
    session.add(row)
    return row


async def list_completed_experiments_for_strategy(
    session: AsyncSession, *, strategy_id: str, limit: int = 20
) -> list[Experiment]:
    """Read-only lookup used by the Readiness Engine / forward-test-evidence
    bridge (task spec §"Readiness Integration"/"Forward Test Integration") —
    never written to by anything outside `run_experiment` above."""
    result = await session.execute(
        select(Experiment)
        .where(Experiment.strategy_id == strategy_id, Experiment.status == "COMPLETED")
        .order_by(Experiment.completed_at.desc())
        .limit(limit)
    )
    return list(result.scalars().all())


async def multiple_testing_stats(session: AsyncSession, user_id: uuid.UUID) -> dict:
    """Task spec §"Multiple Testing Warning": track the number of
    experiments/strategies/markets/configurations tested so a reviewer can
    judge selection-bias risk — never computed from a sample of one."""
    rows = await list_experiments(session, user_id, limit=10_000)
    strategies = {r.strategy_id for r in rows if r.strategy_id}
    markets: set[str] = set()
    fingerprints: set[str] = set()
    for r in rows:
        fingerprints.add(r.config_fingerprint)
        universe = (r.config or {}).get("market_universe") or []
        markets.update(universe)
    return {
        "experiment_count": len(rows),
        "distinct_strategy_count": len(strategies),
        "distinct_market_count": len(markets),
        "distinct_configuration_count": len(fingerprints),
    }


async def finalize_experiment(session: AsyncSession, row: Experiment, *, status: str) -> None:
    row.status = status
    row.completed_at = _utcnow()


async def get_experiment(session: AsyncSession, experiment_id: uuid.UUID) -> Experiment | None:
    return await session.get(Experiment, experiment_id)


async def get_experiment_by_experiment_id(
    session: AsyncSession, experiment_id: str
) -> Experiment | None:
    result = await session.execute(
        select(Experiment).where(Experiment.experiment_id == experiment_id)
    )
    return result.scalar_one_or_none()


async def list_experiments(
    session: AsyncSession, user_id: uuid.UUID, *, limit: int = 100
) -> list[Experiment]:
    result = await session.execute(
        select(Experiment)
        .where(Experiment.user_id == user_id)
        .order_by(Experiment.created_at.desc())
        .limit(limit)
    )
    return list(result.scalars().all())


async def count_experiments(session: AsyncSession, user_id: uuid.UUID) -> int:
    result = await session.execute(select(Experiment).where(Experiment.user_id == user_id))
    return len(result.scalars().all())


# --- Runs ---------------------------------------------------------------


async def create_run(
    session: AsyncSession,
    *,
    experiment_id: uuid.UUID,
    run_type: str,
    variant: str | None,
    window_index: int | None = None,
    parameter_label: str | None = None,
    config: dict | None = None,
) -> ExperimentRun:
    row = ExperimentRun(
        id=uuid.uuid4(),
        experiment_id=experiment_id,
        run_type=run_type,
        variant=variant,
        window_index=window_index,
        parameter_label=parameter_label,
        config=config or {},
    )
    session.add(row)
    return row


async def finalize_run(
    session: AsyncSession,
    row: ExperimentRun,
    *,
    status: str,
    final_capital: Decimal | None,
    num_trades: int,
) -> None:
    row.status = status
    row.final_capital = final_capital
    row.num_trades = num_trades
    row.completed_at = _utcnow()


async def record_metrics(
    session: AsyncSession, run_id: uuid.UUID, metrics: dict[str, tuple[float | None, str | None]]
) -> None:
    """`metrics`: name -> (value, unit). A `None` value is persisted with
    `is_available=False` rather than being silently omitted, so the report
    layer can distinguish "never computed" from "computed as unavailable"."""
    for name, (value, unit) in metrics.items():
        session.add(
            ExperimentMetric(
                id=uuid.uuid4(),
                run_id=run_id,
                name=name,
                value=value,
                unit=unit,
                is_available=value is not None,
                unavailable_reason=None if value is not None else "insufficient sample size",
            )
        )


async def record_trades(session: AsyncSession, run_id: uuid.UUID, trades) -> None:
    for entry in trades:
        session.add(
            ExperimentTrade(
                id=uuid.uuid4(),
                run_id=run_id,
                symbol=entry.symbol,
                side=entry.side.value,
                order_type=entry.order_type.value,
                entry_price=entry.entry_price,
                exit_price=entry.exit_price,
                quantity=entry.quantity,
                gross_pnl=entry.gross_pnl,
                fees=entry.fees,
                slippage=entry.slippage,
                net_pnl=entry.net_pnl,
                opened_at=entry.opened_at,
                closed_at=entry.closed_at,
                reason=entry.reason,
            )
        )


async def record_equity_curve(
    session: AsyncSession, run_id: uuid.UUID, equity_curve: list[tuple[dt.datetime, Decimal]]
) -> None:
    for time, value in equity_curve:
        session.add(
            ExperimentEquityPoint(id=uuid.uuid4(), run_id=run_id, time=time, portfolio_value=value)
        )


async def list_runs(session: AsyncSession, experiment_id: uuid.UUID) -> list[ExperimentRun]:
    result = await session.execute(
        select(ExperimentRun)
        .where(ExperimentRun.experiment_id == experiment_id)
        .order_by(ExperimentRun.started_at)
    )
    return list(result.scalars().all())


async def list_run_trades(session: AsyncSession, run_id: uuid.UUID) -> list[ExperimentTrade]:
    result = await session.execute(select(ExperimentTrade).where(ExperimentTrade.run_id == run_id))
    return list(result.scalars().all())


async def list_run_equity_curve(
    session: AsyncSession, run_id: uuid.UUID
) -> list[ExperimentEquityPoint]:
    result = await session.execute(
        select(ExperimentEquityPoint)
        .where(ExperimentEquityPoint.run_id == run_id)
        .order_by(ExperimentEquityPoint.time)
    )
    return list(result.scalars().all())


async def list_run_metrics(session: AsyncSession, run_id: uuid.UUID) -> list[ExperimentMetric]:
    result = await session.execute(
        select(ExperimentMetric).where(ExperimentMetric.run_id == run_id)
    )
    return list(result.scalars().all())


# --- Warnings -----------------------------------------------------------


async def record_warnings(
    session: AsyncSession, experiment_id: uuid.UUID, run_id: uuid.UUID | None, warnings
) -> None:
    for w in warnings:
        session.add(
            ExperimentWarning(
                id=uuid.uuid4(),
                experiment_id=experiment_id,
                run_id=run_id,
                category=w.category.value,
                severity=w.severity.value,
                message=w.message,
            )
        )


async def list_warnings(session: AsyncSession, experiment_id: uuid.UUID) -> list[ExperimentWarning]:
    result = await session.execute(
        select(ExperimentWarning)
        .where(ExperimentWarning.experiment_id == experiment_id)
        .order_by(ExperimentWarning.created_at)
    )
    return list(result.scalars().all())


# --- Artifacts (reports) --------------------------------------------------


async def save_artifact(
    session: AsyncSession,
    *,
    experiment_id: uuid.UUID,
    run_id: uuid.UUID | None,
    artifact_type: str,
    content: str,
) -> ExperimentArtifact:
    row = ExperimentArtifact(
        id=uuid.uuid4(),
        experiment_id=experiment_id,
        run_id=run_id,
        artifact_type=artifact_type,
        content=content,
    )
    session.add(row)
    return row


async def get_latest_artifact(
    session: AsyncSession, experiment_id: uuid.UUID, artifact_type: str
) -> ExperimentArtifact | None:
    result = await session.execute(
        select(ExperimentArtifact)
        .where(
            ExperimentArtifact.experiment_id == experiment_id,
            ExperimentArtifact.artifact_type == artifact_type,
        )
        .order_by(ExperimentArtifact.created_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


# --- Strategy Candidates (task spec §"Strategy Candidate"/"Human Approval") -


async def create_candidate(
    session: AsyncSession,
    *,
    experiment_id: uuid.UUID,
    user_id: uuid.UUID,
    name: str,
    config_snapshot: dict,
    evidence_summary: dict,
) -> StrategyCandidate:
    row = StrategyCandidate(
        id=uuid.uuid4(),
        experiment_id=experiment_id,
        user_id=user_id,
        name=name,
        status="RESEARCH",
        config_snapshot=config_snapshot,
        evidence_summary=evidence_summary,
    )
    session.add(row)
    return row


async def get_candidate(session: AsyncSession, candidate_id: uuid.UUID) -> StrategyCandidate | None:
    return await session.get(StrategyCandidate, candidate_id)


async def list_candidates(
    session: AsyncSession, user_id: uuid.UUID, *, status: str | None = None, limit: int = 100
) -> list[StrategyCandidate]:
    stmt = (
        select(StrategyCandidate)
        .where(StrategyCandidate.user_id == user_id)
        .order_by(StrategyCandidate.created_at.desc())
        .limit(limit)
    )
    if status is not None:
        stmt = stmt.where(StrategyCandidate.status == status)
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def latest_approved_candidate_for_strategy(
    session: AsyncSession, *, strategy_id: str
) -> StrategyCandidate | None:
    """The current demo-approved version for a strategy, if any — used by
    the regression check (task spec §"Regression": "Compare a candidate
    against the previous approved demo version.")."""
    result = await session.execute(
        select(StrategyCandidate)
        .join(Experiment, StrategyCandidate.experiment_id == Experiment.id)
        .where(
            Experiment.strategy_id == strategy_id,
            StrategyCandidate.status == "APPROVED_FOR_DEMO",
        )
        .order_by(StrategyCandidate.reviewed_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def transition_candidate(
    session: AsyncSession,
    row: StrategyCandidate,
    *,
    status: str,
    reviewed_by: uuid.UUID | None = None,
    review_notes: str | None = None,
) -> None:
    row.status = status
    if reviewed_by is not None:
        row.reviewed_by = reviewed_by
        row.reviewed_at = _utcnow()
    if review_notes is not None:
        row.review_notes = review_notes
