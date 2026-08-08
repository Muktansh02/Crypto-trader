"""Strategy ensemble / Signal Aggregator.

Combines multiple strategies' `Signal`s for the same market+timestamp into
one `AggregatedSignal`. Per CLAUDE.md's task instructions this must NOT
blindly average signals — several explicit, configurable methods are
provided, and unresolved conflicts default to HOLD (never a guess).

This is a deterministic, rule-based aggregator distinct from the future
Decision Pipeline's Signal Aggregator (ARCHITECTURE.md §9.2), which will
additionally combine Forecasting and AI Advisory inputs and apply the Risk
Engine gate. This module only combines Strategy Engine outputs.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum

from app.domain.signal import MarketRegime, Signal, SignalAction


class AggregationMethod(str, Enum):
    MAJORITY_VOTE = "MAJORITY_VOTE"
    WEIGHTED_VOTE = "WEIGHTED_VOTE"
    CONFIDENCE_WEIGHTED = "CONFIDENCE_WEIGHTED"
    REGIME_SELECTED = "REGIME_SELECTED"
    STRATEGY_RANKING = "STRATEGY_RANKING"


@dataclass(frozen=True)
class AggregatedSignal:
    timestamp: datetime
    market: str
    action: SignalAction
    confidence: float
    method: AggregationMethod
    contributing_signals: tuple[Signal, ...]
    regime: MarketRegime
    reason: str
    conflict_detected: bool = False


@dataclass(frozen=True)
class EnsembleConfig:
    method: AggregationMethod = AggregationMethod.CONFIDENCE_WEIGHTED
    strategy_weights: dict[str, float] = field(default_factory=dict)
    strategy_regime_preferences: dict[str, tuple[MarketRegime, ...]] = field(default_factory=dict)
    strategy_ranking: tuple[str, ...] = ()  # highest priority first

    def weight_for(self, strategy_id: str) -> float:
        return self.strategy_weights.get(strategy_id, 1.0)


_TRADEABLE = (SignalAction.BUY, SignalAction.SELL, SignalAction.CLOSE)


def aggregate(
    signals: list[Signal],
    *,
    regime: MarketRegime,
    config: EnsembleConfig | None = None,
) -> AggregatedSignal:
    """Combine signals from possibly multiple strategies (same market/timestamp)
    into one decision, defaulting to HOLD whenever evidence is insufficient
    or contradictory under the chosen method."""
    cfg = config or EnsembleConfig()
    if not signals:
        raise ValueError("aggregate() requires at least one signal")

    market = signals[0].market
    timestamp = max(s.timestamp for s in signals)
    if any(s.market != market for s in signals):
        raise ValueError("all signals must be for the same market")

    conflict = _has_conflict(signals)

    if cfg.method is AggregationMethod.MAJORITY_VOTE:
        result = _majority_vote(signals)
    elif cfg.method is AggregationMethod.WEIGHTED_VOTE:
        result = _weighted_vote(signals, cfg, use_confidence=False)
    elif cfg.method is AggregationMethod.CONFIDENCE_WEIGHTED:
        result = _weighted_vote(signals, cfg, use_confidence=True)
    elif cfg.method is AggregationMethod.REGIME_SELECTED:
        result = _regime_selected(signals, regime, cfg)
    elif cfg.method is AggregationMethod.STRATEGY_RANKING:
        result = _strategy_ranking(signals, cfg)
    else:  # pragma: no cover - exhaustive enum
        raise ValueError(f"unknown aggregation method {cfg.method}")

    action, confidence, reason = result
    return AggregatedSignal(
        timestamp=timestamp,
        market=market,
        action=action,
        confidence=confidence,
        method=cfg.method,
        contributing_signals=tuple(signals),
        regime=regime,
        reason=reason,
        conflict_detected=conflict,
    )


def _has_conflict(signals: list[Signal]) -> bool:
    actions = {s.action for s in signals if s.action in _TRADEABLE}
    return SignalAction.BUY in actions and SignalAction.SELL in actions


def _tally(
    signals: list[Signal], weight_fn: Callable[[Signal], float]
) -> dict[SignalAction, float]:
    tally: dict[SignalAction, float] = {a: 0.0 for a in SignalAction}
    for s in signals:
        tally[s.action] += weight_fn(s)
    return tally


def _winner(tally: dict[SignalAction, float]) -> tuple[SignalAction | None, float]:
    """Highest-scoring TRADEABLE action, or None if HOLD dominates/ties."""
    tradeable = {a: v for a, v in tally.items() if a in _TRADEABLE and v > 0}
    if not tradeable:
        return None, 0.0
    best_score = max(tradeable.values())
    winners = [a for a, v in tradeable.items() if v == best_score]
    if len(winners) > 1:
        return None, 0.0  # tie between two tradeable actions -> unresolved
    return winners[0], best_score


def _majority_vote(signals: list[Signal]) -> tuple[SignalAction, float, str]:
    tally = _tally(signals, lambda s: 1.0)
    action, score = _winner(tally)
    total = len(signals)
    if action is None:
        return (
            SignalAction.HOLD,
            0.0,
            f"no majority among {total} signals: {_describe_tally(tally)}",
        )
    return (
        action,
        score / total,
        f"majority vote {int(score)}/{total} for {action}: {_describe_tally(tally)}",
    )


def _weighted_vote(
    signals: list[Signal], cfg: EnsembleConfig, *, use_confidence: bool
) -> tuple[SignalAction, float, str]:
    def weight_fn(s: Signal) -> float:
        w = cfg.weight_for(s.strategy_id)
        return w * s.strength.model_confidence if use_confidence else w

    tally = _tally(signals, weight_fn)
    action, score = _winner(tally)
    total_weight = sum(tally.values()) or 1.0
    method_name = "confidence-weighted" if use_confidence else "weighted"
    if action is None:
        return (
            SignalAction.HOLD,
            0.0,
            f"no {method_name} consensus: {_describe_tally(tally)}",
        )
    return (
        action,
        min(1.0, score / total_weight),
        f"{method_name} vote favors {action} "
        f"(score {score:.2f}/{total_weight:.2f}): {_describe_tally(tally)}",
    )


def _regime_selected(
    signals: list[Signal], regime: MarketRegime, cfg: EnsembleConfig
) -> tuple[SignalAction, float, str]:
    eligible = [
        s
        for s in signals
        if regime in cfg.strategy_regime_preferences.get(s.strategy_id, ())
        and s.action in _TRADEABLE
    ]
    if not eligible:
        return (
            SignalAction.HOLD,
            0.0,
            f"no strategy declares {regime} as a preferred regime among contributors",
        )
    best = max(eligible, key=lambda s: s.strength.model_confidence)
    ties = [s for s in eligible if s.strength.model_confidence == best.strength.model_confidence]
    if len(ties) > 1 and len({s.action for s in ties}) > 1:
        return SignalAction.HOLD, 0.0, f"regime-eligible strategies disagree in {regime}"
    return (
        best.action,
        best.strength.model_confidence,
        f"regime-selected: {best.strategy_id} prefers {regime}, action={best.action}",
    )


def _strategy_ranking(
    signals: list[Signal], cfg: EnsembleConfig
) -> tuple[SignalAction, float, str]:
    by_id = {s.strategy_id: s for s in signals}
    for strategy_id in cfg.strategy_ranking:
        s = by_id.get(strategy_id)
        if s is not None and s.action in _TRADEABLE:
            return (
                s.action,
                s.strength.model_confidence,
                f"ranked strategy {strategy_id} wins: {s.action}",
            )
    return SignalAction.HOLD, 0.0, "no ranked strategy produced a tradeable signal"


def _describe_tally(tally: dict[SignalAction, float]) -> str:
    return ", ".join(f"{a.value}={v:.2f}" for a, v in tally.items() if v)
