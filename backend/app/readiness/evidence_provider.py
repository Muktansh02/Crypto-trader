"""`ForwardTestEvidenceProvider` — the evidence adapter/source the task
spec's "READINESS INTEGRATION" section calls for: supplies duration,
trades, returns, drawdown, risk events, operational reliability, execution
reliability, model performance, etc. to the Readiness Engine. Pulls only
already-persisted rows — never recomputes or infers evidence that isn't
actually there."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from sqlalchemy.ext.asyncio import AsyncSession

from app.db import demo_repository as demo_repo
from app.db import forward_test_repository as ft_repo
from app.db import research_repository as research_repo
from app.db.models import (
    Backtest,
    DemoTrade,
    Experiment,
    ForwardTestAlert,
    ForwardTestDecision,
    ForwardTestMarketDataEvent,
    ForwardTestMetricsSnapshot,
    ForwardTestReconciliationRun,
    ForwardTestSession,
)


@dataclass
class ForwardTestEvidence:
    session: ForwardTestSession
    decisions: list[ForwardTestDecision] = field(default_factory=list)
    trades: list[DemoTrade] = field(default_factory=list)
    reconciliation_runs: list[ForwardTestReconciliationRun] = field(default_factory=list)
    market_data_events: list[ForwardTestMarketDataEvent] = field(default_factory=list)
    alerts: list[ForwardTestAlert] = field(default_factory=list)
    metrics_snapshots: list[ForwardTestMetricsSnapshot] = field(default_factory=list)
    baseline_backtest: Backtest | None = None
    # Task spec §"Readiness Integration": "The Research Lab must provide
    # evidence to the Readiness Engine." Read-only — completed `Experiment`
    # rows (`app.db.research_repository`, never mutated here) whose
    # `strategy_id` matches one of this session's `strategy_ids`, plus a
    # count of CRITICAL-severity research warnings recorded against them
    # (overfitting, poor out-of-sample performance, fragile parameter
    # region, etc.) — never fabricated when no matching experiment exists.
    research_experiments: list[Experiment] = field(default_factory=list)
    research_critical_warning_count: int = 0


class ForwardTestEvidenceProvider:
    async def collect(self, session: AsyncSession, *, session_id: uuid.UUID) -> ForwardTestEvidence:
        row = await ft_repo.get_session(session, session_id)
        if row is None:
            raise ValueError(f"forward test session {session_id} not found")

        decisions = await ft_repo.list_decisions(session, session_id=session_id, limit=100_000)
        reconciliation_runs = await ft_repo.list_reconciliation_runs(
            session, session_id=session_id, limit=1000
        )
        market_data_events = await ft_repo.list_market_data_events(
            session, session_id=session_id, limit=1000
        )
        alerts = await ft_repo.list_alerts(session, session_id=session_id, limit=1000)
        metrics_snapshots = await ft_repo.latest_metrics_snapshots(session, session_id=session_id)
        trades = await demo_repo.list_demo_trades(session, row.demo_account_id, limit=100_000)

        baseline_backtest = None
        if row.baseline_backtest_id is not None:
            baseline_backtest = await demo_repo.get_backtest(session, row.baseline_backtest_id)

        research_experiments: list[Experiment] = []
        seen_experiment_ids: set = set()
        for strategy_id in row.strategy_ids or []:
            for experiment in await research_repo.list_completed_experiments_for_strategy(
                session, strategy_id=strategy_id
            ):
                if experiment.id not in seen_experiment_ids:
                    seen_experiment_ids.add(experiment.id)
                    research_experiments.append(experiment)

        research_critical_warning_count = 0
        for experiment in research_experiments:
            warnings = await research_repo.list_warnings(session, experiment.id)
            research_critical_warning_count += sum(1 for w in warnings if w.severity == "CRITICAL")

        return ForwardTestEvidence(
            session=row,
            decisions=decisions,
            trades=trades,
            reconciliation_runs=reconciliation_runs,
            market_data_events=market_data_events,
            alerts=alerts,
            metrics_snapshots=metrics_snapshots,
            baseline_backtest=baseline_backtest,
            research_experiments=research_experiments,
            research_critical_warning_count=research_critical_warning_count,
        )
