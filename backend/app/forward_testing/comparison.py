"""Forward-vs-backtest comparison (task spec "FORWARD VS BACKTEST" /
"DIVERGENCE": "backtest Sharpe = 2.1, forward Sharpe = 0.4 -> Flag:
BACKTEST_FORWARD_DIVERGENCE"). Uses whatever `Backtest` row a session was
configured with as `baseline_backtest_id` — never invents one. If none was
configured, comparison is INSUFFICIENT_EVIDENCE, not a fabricated
"no divergence" result.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.db.models import Backtest
from app.forward_testing.metrics import ScopedMetrics
from app.forward_testing.models import DriftThresholds

DIVERGENCE_FLAG = "BACKTEST_FORWARD_DIVERGENCE"


@dataclass
class ComparisonResult:
    available: bool
    divergence_detected: bool = False
    reasons: list[str] = field(default_factory=list)
    backtest: dict = field(default_factory=dict)
    forward: dict = field(default_factory=dict)


def compare_forward_to_backtest(
    *,
    baseline_backtest: Backtest | None,
    forward_metrics: ScopedMetrics,
    thresholds: DriftThresholds,
) -> ComparisonResult:
    if baseline_backtest is None:
        return ComparisonResult(available=False, reasons=["no baseline_backtest_id configured"])
    if forward_metrics.insufficient_sample:
        return ComparisonResult(
            available=False,
            reasons=[
                f"forward sample size {forward_metrics.sample_size} below minimum "
                f"{thresholds.minimum_sample_size} — comparison would be unreliable"
            ],
        )

    backtest_summary = {
        "sharpe_ratio": _to_float(baseline_backtest.sharpe_ratio),
        "sortino_ratio": _to_float(baseline_backtest.sortino_ratio),
        "max_drawdown_pct": _to_float(baseline_backtest.max_drawdown_pct),
        "win_rate": _to_float(baseline_backtest.win_rate),
        "profit_factor": _to_float(baseline_backtest.profit_factor),
        "num_trades": baseline_backtest.num_trades,
    }
    forward_summary = {
        "sharpe_ratio": forward_metrics.metrics.get("sharpe_ratio"),
        "sortino_ratio": forward_metrics.metrics.get("sortino_ratio"),
        "max_drawdown_pct": forward_metrics.metrics.get("max_drawdown_pct"),
        "win_rate": forward_metrics.metrics.get("win_rate"),
        "profit_factor": forward_metrics.metrics.get("profit_factor"),
        "num_trades": forward_metrics.sample_size,
    }

    divergence = False
    reasons: list[str] = []
    bt_sharpe = backtest_summary["sharpe_ratio"]
    fwd_sharpe = forward_summary["sharpe_ratio"]
    if bt_sharpe is not None and fwd_sharpe is not None:
        delta = abs(bt_sharpe - fwd_sharpe)
        if delta >= thresholds.sharpe_divergence_threshold:
            divergence = True
            reasons.append(
                f"Sharpe divergence {delta:.2f} >= threshold "
                f"{thresholds.sharpe_divergence_threshold} (backtest={bt_sharpe:.2f}, "
                f"forward={fwd_sharpe:.2f})"
            )

    return ComparisonResult(
        available=True,
        divergence_detected=divergence,
        reasons=reasons,
        backtest=backtest_summary,
        forward=forward_summary,
    )


def _to_float(value) -> float | None:
    return float(value) if value is not None else None
