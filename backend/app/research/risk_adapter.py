"""Wires the full `app.risk.pipeline.RiskEngine` (not just the simpler
`BasicDemoRiskGate` every other backtest uses) into a research run — this is
what makes ablation variant F ("Strategy + Forecast + LLM + Risk") different
from variant E. See `RISK_ENGINE.md`/`docs/risk-engine.md` for the engine
itself; nothing here reimplements risk logic, it only builds the
`RiskDecisionContext` the engine needs from data the pipeline already has at
the current simulated bar (no look-ahead — every timestamp field below is
`as_of`, since a backtest replay has no independently-staggered data feeds)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.domain.position import PositionState
from app.domain.risk import RiskStatus
from app.domain.signal import Signal
from app.research.config import RiskProfileChoice, RiskSpec
from app.risk import config as risk_config
from app.risk.context import RiskDecisionContext
from app.risk.pipeline import RiskEngine

_PROFILE_BUILDERS = {
    RiskProfileChoice.CONSERVATIVE: risk_config.conservative,
    RiskProfileChoice.BALANCED: risk_config.balanced,
    RiskProfileChoice.AGGRESSIVE: risk_config.aggressive,
}


def build_risk_engine(spec: RiskSpec, *, total_capital: float, now: datetime) -> RiskEngine:
    """One `RiskEngine` instance per research run (variant F), carrying
    state (capital reservations, drawdown tracker, loss streaks) across the
    whole simulated period — mirrors how one `RiskEngine` would back one
    running account in production."""
    builder = _PROFILE_BUILDERS[spec.profile]
    configuration = builder(total_capital, actor="research_lab", reason="experiment run", now=now)
    return RiskEngine(config=configuration)


@dataclass(frozen=True)
class RiskSizingResult:
    approved_quantity: float
    approved_capital: float
    status: RiskStatus
    reason: str
    reservation_id: str | None


def evaluate_signal(
    engine: RiskEngine,
    *,
    signal: Signal,
    position: PositionState,
    current_price: float,
    entry_price: float | None,
    available_capital: float,
    as_of: datetime,
    atr_pct: float | None,
    spread_pct: float | None,
    evidence_agreement_score: float | None,
) -> RiskSizingResult:
    """Builds a `RiskDecisionContext` from already-known, past-only bar/
    signal/position data and runs it through the full Risk Engine pipeline.

    `RiskDecisionContext` has no "requested quantity" field — the engine's
    own position-sizing methods (fixed-capital/%, risk-per-trade, ATR-based,
    ...) determine size from configuration + market conditions, bounded
    above by `requested_capital` (task spec's "never increases" invariant:
    `approved_capital <= requested_capital`). `available_capital` is passed
    as that upper bound — the most this signal could possibly deploy (the
    account's available cash for a BUY, or the current position's notional
    value for a SELL/CLOSE) — not a pre-sized order.

    `allow_missing_stop_loss=True`: the research strategies here (baselines
    and the 5 reference strategies) don't all set a `stop_loss` on every
    `Signal`, and this backtest-scale gate is about sizing/exposure/
    circuit-breaker behavior, not Live-mode's stricter "no stop, no trade"
    rule (`RISK_ENGINE.md` §5, which applies specifically to Live)."""
    ctx = RiskDecisionContext(
        as_of=as_of,
        strategy_id=signal.strategy_id,
        signal=signal,
        position=position,
        current_price=current_price,
        entry_price=entry_price,
        atr=None,
        atr_pct=atr_pct,
        spread_pct=spread_pct,
        expected_slippage_pct=spread_pct,
        evidence_agreement_score=evidence_agreement_score,
        requested_capital=max(0.0, available_capital),
        market_data_timestamp=as_of,
        strategy_signal_timestamp=signal.timestamp,
        portfolio_state_timestamp=as_of,
        allow_missing_stop_loss=True,
    )
    decision = engine.evaluate(ctx)
    reservation_id = decision.metadata.get("reservation_id") if decision.metadata else None
    return RiskSizingResult(
        approved_quantity=max(0.0, decision.approved_quantity),
        approved_capital=max(0.0, decision.approved_capital),
        status=decision.status,
        reason=decision.reason,
        reservation_id=reservation_id,
    )
