"""Backtest/forward-test divergence + performance drift (task spec
§"Demo Forward Test Comparison"/"Drift Detection").

**Important limitation, documented rather than hidden**: `ROADMAP.md` Phase
11 (Forward Testing — continuous, unattended paper-trading validation
against live data) has not been built yet (see `CLAUDE.md` §3/§9). There is
no live forward-test feed for this module to compare against. Until that
phase exists, this module's "forward" comparison uses the *last* chronological
walk-forward out-of-sample window as a forward-test stand-in — the most
recent slice of history the strategy hasn't been tuned against — which is a
reasonable proxy for "how did this perform on data closest to the present"
but is explicitly NOT the same guarantee a continuously-running forward test
gives (no live execution latency, no live data-feed quirks, no real
unattended operation). Replace this module's data source with the real
Forward-Test Runner's results the moment that phase exists — the comparison
logic itself (`compare_backtest_to_forward`) does not need to change."""

from __future__ import annotations

from dataclasses import dataclass

from app.research.metrics_ext import ExtendedMetrics
from app.research.walk_forward import WalkForwardResult
from app.research.warnings_engine import ResearchWarning, check_backtest_forward_divergence


@dataclass
class DriftReport:
    backtest_metrics: ExtendedMetrics
    forward_proxy_metrics: ExtendedMetrics | None
    is_proxy: bool
    warnings: list[ResearchWarning]


def forward_proxy_from_walk_forward(
    walk_forward: WalkForwardResult | None,
) -> ExtendedMetrics | None:
    """The most recent walk-forward out-of-sample window stands in for a
    forward test — see module docstring for why this is a documented proxy,
    not the real thing."""
    if walk_forward is None or not walk_forward.windows:
        return None
    return walk_forward.windows[-1].metrics


def compare_backtest_to_forward(
    backtest_metrics: ExtendedMetrics, walk_forward: WalkForwardResult | None
) -> DriftReport:
    proxy = forward_proxy_from_walk_forward(walk_forward)
    warnings = check_backtest_forward_divergence(backtest_metrics, proxy)
    return DriftReport(
        backtest_metrics=backtest_metrics,
        forward_proxy_metrics=proxy,
        is_proxy=True,
        warnings=warnings,
    )
