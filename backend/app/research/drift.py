"""Backtest/forward-test divergence + performance drift (task spec
§"Demo Forward Test Comparison"/"Drift Detection"/"Forward Test
Integration").

**Phase 12 update**: a real Forward-Test Runner and Readiness Engine now
exist (`app/forward_testing/`, `app/readiness/` — built in a separate
session and merged onto this trunk, `DECISIONS.md` ADR-038). `pull_real_forward_metrics`
below pulls a real, completed `ForwardTestSession`'s rolling "all" metrics
snapshot for a given strategy when one exists — historical forward-test
results are read, never modified (task spec §"Forward Test Integration":
"Do not modify historical forward-test results."). When no real forward-test
evidence exists yet for a strategy, this module falls back to the *last*
chronological walk-forward out-of-sample window as a documented proxy — the
most recent slice of history the strategy hasn't been tuned against, which
is a reasonable stand-in for "how did this perform on data closest to the
present" but is explicitly NOT the same guarantee a continuously-running,
live-data forward test gives (no live execution latency, no live data-feed
quirks, no genuinely unattended operation)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.research.metrics_ext import ExtendedMetrics
from app.research.walk_forward import WalkForwardResult
from app.research.warnings_engine import ResearchWarning, check_backtest_forward_divergence


@dataclass
class DriftReport:
    backtest_metrics: ExtendedMetrics
    forward_proxy_metrics: ExtendedMetrics | None
    is_proxy: bool
    warnings: list[ResearchWarning]
    forward_test_session_id: uuid.UUID | None = None


def forward_proxy_from_walk_forward(
    walk_forward: WalkForwardResult | None,
) -> ExtendedMetrics | None:
    """The most recent walk-forward out-of-sample window stands in for a
    forward test — see module docstring for why this is a documented proxy,
    not the real thing."""
    if walk_forward is None or not walk_forward.windows:
        return None
    return walk_forward.windows[-1].metrics


async def pull_real_forward_metrics(
    session: AsyncSession, *, strategy_id: str
) -> tuple[Decimal | None, uuid.UUID | None]:
    """Reads (never writes) the most recent COMPLETED `ForwardTestSession`
    for `strategy_id` and its "all"/"session"-scoped metrics snapshot's
    `total_return_pct`. Returns `(None, None)` when no such session/snapshot
    exists — never fabricated."""
    from app.db import forward_test_repository as ft_repo

    sessions = await ft_repo.list_sessions_by_status(session, ("COMPLETED",))
    matching = [s for s in sessions if strategy_id in (s.strategy_ids or [])]
    if not matching:
        return None, None
    latest = max(matching, key=lambda s: s.end_time or s.created_at)
    snapshots = await ft_repo.latest_metrics_snapshots(session, session_id=latest.id)
    for snap in snapshots:
        if snap.window == "all" and snap.scope_type == "session" and not snap.insufficient_sample:
            value = snap.metrics.get("total_return_pct")
            if value is not None:
                return Decimal(str(value)), latest.id
    return None, latest.id


def compare_backtest_to_forward(
    backtest_metrics: ExtendedMetrics,
    walk_forward: WalkForwardResult | None,
    *,
    real_forward_return_pct: Decimal | None = None,
    forward_test_session_id: uuid.UUID | None = None,
) -> DriftReport:
    """Prefers real forward-test evidence (`real_forward_return_pct`, from
    `pull_real_forward_metrics`) over the walk-forward proxy when the caller
    has it — falls back to the proxy otherwise, exactly as before."""
    if real_forward_return_pct is not None:
        bt_ret = backtest_metrics.core.total_return_pct
        warnings: list[ResearchWarning] = []
        if bt_ret is not None and abs(bt_ret - real_forward_return_pct) >= Decimal(20):
            from app.research.warnings_engine import ResearchWarning as _RW
            from app.research.warnings_engine import WarningCategory, WarningSeverity

            warnings = [
                _RW(
                    WarningCategory.BACKTEST_FORWARD_DIVERGENCE,
                    WarningSeverity.CRITICAL,
                    f"BACKTEST / FORWARD TEST DIVERGENCE: backtest return {bt_ret:.2f}% vs. "
                    f"real forward-test return {real_forward_return_pct:.2f}% differ by more "
                    "than 20pp",
                )
            ]
        return DriftReport(
            backtest_metrics=backtest_metrics,
            forward_proxy_metrics=None,
            is_proxy=False,
            warnings=warnings,
            forward_test_session_id=forward_test_session_id,
        )

    proxy = forward_proxy_from_walk_forward(walk_forward)
    warnings = check_backtest_forward_divergence(backtest_metrics, proxy)
    return DriftReport(
        backtest_metrics=backtest_metrics,
        forward_proxy_metrics=proxy,
        is_proxy=True,
        warnings=warnings,
        forward_test_session_id=forward_test_session_id,
    )
