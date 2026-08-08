from __future__ import annotations

import datetime as dt
from decimal import Decimal

from app.research.metrics_ext import compute_extended_metrics


def curve(values: list[int], *, start_hours=0) -> list[tuple[dt.datetime, Decimal]]:
    start = dt.datetime(2025, 1, 1, tzinfo=dt.UTC)
    return [(start + dt.timedelta(hours=start_hours + i), Decimal(v)) for i, v in enumerate(values)]


class TestCriticalDrawdown:
    """CRITICAL DRAWDOWN TEST (task spec): a hand-calculable equity curve
    with a known peak, trough, and recovery must produce the exact expected
    max-drawdown percentage and episode boundaries."""

    def test_single_drawdown_episode_matches_hand_calculation(self):
        # Peak 1000 at t=0, trough 800 at t=2 (20% drawdown), recovers to
        # 1000 at t=4, then a new peak 1100 at t=5 with no further drawdown.
        equity = curve([1000, 900, 800, 900, 1000, 1100])
        metrics = compute_extended_metrics(
            equity_curve=equity, trades=[], initial_capital=Decimal(1000)
        )

        assert metrics.core.max_drawdown_pct == Decimal(20)
        assert len(metrics.drawdown_episodes) == 1
        episode = metrics.drawdown_episodes[0]
        assert episode.peak_value == Decimal(1000)
        assert episode.trough_value == Decimal(800)
        assert episode.drawdown_pct == Decimal(20)
        assert episode.recovery_time_seconds is not None
        assert episode.recovery_time_seconds > 0

    def test_never_recovered_drawdown_has_no_recovery_time(self):
        equity = curve([1000, 900, 800])
        metrics = compute_extended_metrics(
            equity_curve=equity, trades=[], initial_capital=Decimal(1000)
        )
        assert len(metrics.drawdown_episodes) == 1
        assert metrics.drawdown_episodes[0].recovery_time_seconds is None

    def test_monotonically_increasing_equity_has_no_drawdown(self):
        equity = curve([1000, 1100, 1200, 1300])
        metrics = compute_extended_metrics(
            equity_curve=equity, trades=[], initial_capital=Decimal(1000)
        )
        assert metrics.drawdown_episodes == []
        assert metrics.core.max_drawdown_pct == Decimal(0)


class TestTailRiskAndTradeDistribution:
    def test_insufficient_samples_labeled_unavailable_not_fabricated(self):
        metrics = compute_extended_metrics(
            equity_curve=[], trades=[], initial_capital=Decimal(1000)
        )
        assert metrics.tail_risk.value_at_risk_95_pct is None
        assert metrics.tail_risk.warnings
        assert metrics.trade_distribution.profit_concentration_top1_pct is None
        assert metrics.trade_distribution.warnings
