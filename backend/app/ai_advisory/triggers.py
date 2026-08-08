"""Event-driven trigger system.

Task requirement "TRIGGER SYSTEM" / "MARKET ANALYSIS MODES": the LLM must
not be called on every tick. `TriggerEvaluator` is stateful per-market and
decides, from a stream of evidence snapshots, whether *any* call is
warranted and which `AnalysisMode` fits — a strong/conflicting strategy
signal or regime change triggers `TRADE_SETUP`, a scheduled interval
triggers `PERIODIC_DEEP`, otherwise a much cheaper `REALTIME_LIGHT` check is
allowed only after its own cooldown. `POST_TRADE` is never triggered here —
it's invoked explicitly by the caller when a demo trade actually closes
(`post_trade.py`).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum

from app.ai_advisory.config import AnalysisMode, LLMAdvisoryConfig
from app.ai_advisory.evidence import DecisionEvidence
from app.domain.signal import MarketRegime, SignalAction


class TriggerEvent(str, Enum):
    STRONG_SIGNAL = "STRONG_SIGNAL"
    SIGNAL_CONFLICT = "SIGNAL_CONFLICT"
    REGIME_CHANGE = "REGIME_CHANGE"
    FORECAST_CHANGE = "FORECAST_CHANGE"
    VOLATILITY_SPIKE = "VOLATILITY_SPIKE"
    LARGE_PRICE_MOVE = "LARGE_PRICE_MOVE"
    POSITION_RISK_CHANGE = "POSITION_RISK_CHANGE"
    SCHEDULED_PERIODIC = "SCHEDULED_PERIODIC"
    COOLDOWN_ELAPSED = "COOLDOWN_ELAPSED"


@dataclass(frozen=True)
class TriggerDecision:
    should_call: bool
    mode: AnalysisMode | None
    events: tuple[TriggerEvent, ...]
    reason: str


_STRONG_SIGNAL_THRESHOLD = 0.7


@dataclass
class _MarketState:
    last_regime: MarketRegime | None = None
    last_volatility_atr_pct: float | None = None
    last_price: float | None = None
    last_call_at: datetime | None = None
    last_periodic_at: datetime | None = None
    last_exposure_fraction: float | None = None


class TriggerEvaluator:
    """One instance per running system (or per market, at the caller's
    discretion) — holds no evidence history beyond the last snapshot per
    market, so memory is bounded regardless of how long it runs."""

    def __init__(self, config: LLMAdvisoryConfig) -> None:
        self._config = config
        self._state: dict[str, _MarketState] = {}

    def evaluate(self, evidence: DecisionEvidence) -> TriggerDecision:
        state = self._state.setdefault(evidence.market, _MarketState())
        events: list[TriggerEvent] = []

        actions = {s.action for s in evidence.strategy_signals}
        if SignalAction.BUY in actions and SignalAction.SELL in actions:
            events.append(TriggerEvent.SIGNAL_CONFLICT)
        if any(s.strength >= _STRONG_SIGNAL_THRESHOLD for s in evidence.strategy_signals):
            events.append(TriggerEvent.STRONG_SIGNAL)

        if state.last_regime is not None and state.last_regime != evidence.regime:
            events.append(TriggerEvent.REGIME_CHANGE)

        if (
            state.last_volatility_atr_pct is not None
            and evidence.volatility_atr_pct is not None
            and state.last_volatility_atr_pct > 0
        ):
            change_pct = (
                abs(evidence.volatility_atr_pct - state.last_volatility_atr_pct)
                / state.last_volatility_atr_pct
                * 100
            )
            if change_pct >= self._config.volatility_change_trigger_pct:
                events.append(TriggerEvent.VOLATILITY_SPIKE)

        if state.last_price is not None and state.last_price > 0:
            move_pct = abs(evidence.current_price - state.last_price) / state.last_price * 100
            if move_pct >= self._config.price_move_trigger_pct:
                events.append(TriggerEvent.LARGE_PRICE_MOVE)

        if (
            state.last_exposure_fraction is not None
            and abs(evidence.portfolio.current_exposure_fraction - state.last_exposure_fraction)
            >= 0.2
        ):
            events.append(TriggerEvent.POSITION_RISK_CHANGE)

        is_periodic_due = (
            state.last_periodic_at is None
            or (evidence.timestamp - state.last_periodic_at).total_seconds()
            >= self._config.periodic_deep_analysis_interval_seconds
        )
        if is_periodic_due:
            events.append(TriggerEvent.SCHEDULED_PERIODIC)

        state.last_regime = evidence.regime
        state.last_volatility_atr_pct = evidence.volatility_atr_pct
        state.last_price = evidence.current_price
        state.last_exposure_fraction = evidence.portfolio.current_exposure_fraction

        mode = self._select_mode(events)
        if mode is None:
            return TriggerDecision(
                should_call=False,
                mode=None,
                events=tuple(events),
                reason="no trigger condition met",
            )

        cooldown_ok = (
            state.last_call_at is None
            or (evidence.timestamp - state.last_call_at).total_seconds()
            >= self._config.min_seconds_between_calls_per_market
        )
        if not cooldown_ok and mode is AnalysisMode.REALTIME_LIGHT:
            return TriggerDecision(
                should_call=False,
                mode=None,
                events=tuple(events),
                reason="cooldown active for realtime-light analysis",
            )

        state.last_call_at = evidence.timestamp
        if TriggerEvent.SCHEDULED_PERIODIC in events and mode is AnalysisMode.PERIODIC_DEEP:
            state.last_periodic_at = evidence.timestamp

        return TriggerDecision(
            should_call=True,
            mode=mode,
            events=tuple(events),
            reason=f"triggered by: {[e.value for e in events]}",
        )

    @staticmethod
    def _select_mode(events: list[TriggerEvent]) -> AnalysisMode | None:
        if not events:
            return None
        if TriggerEvent.SCHEDULED_PERIODIC in events and len(events) == 1:
            return AnalysisMode.PERIODIC_DEEP
        if any(
            e in events
            for e in (
                TriggerEvent.STRONG_SIGNAL,
                TriggerEvent.SIGNAL_CONFLICT,
                TriggerEvent.REGIME_CHANGE,
                TriggerEvent.POSITION_RISK_CHANGE,
            )
        ):
            return AnalysisMode.TRADE_SETUP
        if TriggerEvent.SCHEDULED_PERIODIC in events:
            return AnalysisMode.PERIODIC_DEEP
        if TriggerEvent.VOLATILITY_SPIKE in events or TriggerEvent.LARGE_PRICE_MOVE in events:
            return AnalysisMode.REALTIME_LIGHT
        return None
