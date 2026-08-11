"""Drift detection (task spec "DRIFT" / "DRIFT STATES": NORMAL/WATCH/
DEGRADED/HALTED / "AUTOMATIC SAFETY RESPONSE": "If severe degradation
occurs: HALT NEW DEMO TRADES while preserving monitoring and historical
evidence.").

Compares a session's own recent trades against its own earlier baseline
(the only baseline available without an external, already-validated
reference) — win-rate drop, consecutive-loss streak, and drawdown, each
against the configurable thresholds in `ForwardTestSessionConfig.drift_thresholds`.
Deliberately does **not** retrain or adjust anything (task spec "NO
AUTOMATIC STRATEGY RETRAINING" / "NO PARAMETER SELF-OPTIMIZATION") — this
module only classifies state, never mutates strategy/risk configuration.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from app.db.models import DemoTrade
from app.forward_testing.models import DriftState, DriftThresholds

_BASELINE_MIN_TRADES = 10
_RECENT_WINDOW_TRADES = 10


@dataclass
class DriftAssessment:
    state: DriftState
    reasons: list[str] = field(default_factory=list)
    detail: dict = field(default_factory=dict)


def _win_rate(trades: list[DemoTrade]) -> float | None:
    if not trades:
        return None
    wins = sum(1 for t in trades if t.net_pnl > 0)
    return (wins / len(trades)) * 100.0


def _max_consecutive_losses(trades: list[DemoTrade]) -> int:
    streak = 0
    worst = 0
    for t in sorted(trades, key=lambda x: x.closed_at):
        if t.net_pnl < 0:
            streak += 1
            worst = max(worst, streak)
        else:
            streak = 0
    return worst


def _drawdown_pct(equity_curve: list[Decimal]) -> float:
    if not equity_curve:
        return 0.0
    peak = equity_curve[0]
    worst = 0.0
    for value in equity_curve:
        peak = max(peak, value)
        if peak > 0:
            worst = max(worst, float((peak - value) / peak * 100))
    return worst


def evaluate_drift(
    *,
    all_trades: list[DemoTrade],
    equity_curve: list[Decimal],
    thresholds: DriftThresholds,
) -> DriftAssessment:
    if len(all_trades) < thresholds.minimum_sample_size:
        return DriftAssessment(
            state=DriftState.NORMAL,
            reasons=["insufficient sample size — drift cannot yet be assessed"],
            detail={"sample_size": len(all_trades)},
        )

    ordered = sorted(all_trades, key=lambda t: t.closed_at)
    baseline = ordered[: max(_BASELINE_MIN_TRADES, len(ordered) // 3)]
    recent = ordered[-_RECENT_WINDOW_TRADES:]

    baseline_win_rate = _win_rate(baseline)
    recent_win_rate = _win_rate(recent)
    win_rate_drop_pp = (
        (baseline_win_rate - recent_win_rate)
        if baseline_win_rate is not None and recent_win_rate is not None
        else 0.0
    )
    consecutive_losses = _max_consecutive_losses(recent)
    drawdown_pct = _drawdown_pct(equity_curve)

    reasons: list[str] = []
    state = DriftState.NORMAL

    def _escalate(new_state: DriftState, reason: str) -> None:
        nonlocal state
        order = [DriftState.NORMAL, DriftState.WATCH, DriftState.DEGRADED, DriftState.HALTED]
        if order.index(new_state) > order.index(state):
            state = new_state
        reasons.append(reason)

    if win_rate_drop_pp >= thresholds.win_rate_drop_degraded_pp:
        _escalate(
            DriftState.DEGRADED,
            f"win rate dropped {win_rate_drop_pp:.1f}pp (baseline {baseline_win_rate:.1f}% -> "
            f"recent {recent_win_rate:.1f}%), exceeds degraded threshold "
            f"{thresholds.win_rate_drop_degraded_pp}pp",
        )
    elif win_rate_drop_pp >= thresholds.win_rate_drop_watch_pp:
        _escalate(DriftState.WATCH, f"win rate dropped {win_rate_drop_pp:.1f}pp")

    if consecutive_losses >= thresholds.consecutive_losses_degraded:
        _escalate(
            DriftState.DEGRADED, f"{consecutive_losses} consecutive losing trades in recent window"
        )
    elif consecutive_losses >= thresholds.consecutive_losses_watch:
        _escalate(DriftState.WATCH, f"{consecutive_losses} consecutive losing trades")

    if drawdown_pct >= thresholds.drawdown_halted_pct:
        _escalate(DriftState.HALTED, f"drawdown {drawdown_pct:.1f}% exceeds halted threshold")
    elif drawdown_pct >= thresholds.drawdown_degraded_pct:
        _escalate(DriftState.DEGRADED, f"drawdown {drawdown_pct:.1f}% exceeds degraded threshold")
    elif drawdown_pct >= thresholds.drawdown_watch_pct:
        _escalate(DriftState.WATCH, f"drawdown {drawdown_pct:.1f}% exceeds watch threshold")

    return DriftAssessment(
        state=state,
        reasons=reasons,
        detail={
            "baseline_win_rate": baseline_win_rate,
            "recent_win_rate": recent_win_rate,
            "win_rate_drop_pp": win_rate_drop_pp,
            "consecutive_losses": consecutive_losses,
            "drawdown_pct": drawdown_pct,
        },
    )
