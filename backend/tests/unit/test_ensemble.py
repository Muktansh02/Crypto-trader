from __future__ import annotations

from datetime import UTC, datetime

from app.domain.signal import MarketRegime, Signal, SignalAction, SignalStrength
from app.strategies.ensemble import AggregationMethod, EnsembleConfig, aggregate
from app.strategies.market_types import Timeframe

NOW = datetime(2024, 1, 1, tzinfo=UTC)


def _signal(strategy_id, action, confidence, strength=0.8, regime=MarketRegime.UNKNOWN) -> Signal:
    return Signal(
        timestamp=NOW,
        market="BTCINR",
        timeframe=Timeframe.H1,
        strategy_id=strategy_id,
        strategy_version="v1",
        action=action,
        strength=SignalStrength(strength=strength, model_confidence=confidence),
        regime=regime,
        reason="test",
        data_timestamp=NOW,
    )


def test_majority_vote_picks_the_most_common_action():
    signals = [
        _signal("a", SignalAction.BUY, 0.9),
        _signal("b", SignalAction.BUY, 0.6),
        _signal("c", SignalAction.HOLD, 0.0),
    ]
    result = aggregate(
        signals,
        regime=MarketRegime.UNKNOWN,
        config=EnsembleConfig(method=AggregationMethod.MAJORITY_VOTE),
    )
    assert result.action == SignalAction.BUY


def test_conflicting_buy_and_sell_defaults_to_hold_under_majority_vote():
    signals = [_signal("a", SignalAction.BUY, 0.9), _signal("b", SignalAction.SELL, 0.9)]
    result = aggregate(
        signals,
        regime=MarketRegime.UNKNOWN,
        config=EnsembleConfig(method=AggregationMethod.MAJORITY_VOTE),
    )
    assert result.action == SignalAction.HOLD
    assert result.conflict_detected


def test_weighted_vote_respects_configured_weights():
    signals = [_signal("trend", SignalAction.BUY, 0.5), _signal("mean-rev", SignalAction.SELL, 0.5)]
    cfg = EnsembleConfig(
        method=AggregationMethod.WEIGHTED_VOTE, strategy_weights={"trend": 3.0, "mean-rev": 1.0}
    )
    result = aggregate(signals, regime=MarketRegime.UNKNOWN, config=cfg)
    assert result.action == SignalAction.BUY


def test_confidence_weighted_favors_higher_confidence_signal():
    signals = [_signal("a", SignalAction.BUY, 0.95), _signal("b", SignalAction.SELL, 0.1)]
    cfg = EnsembleConfig(method=AggregationMethod.CONFIDENCE_WEIGHTED)
    result = aggregate(signals, regime=MarketRegime.UNKNOWN, config=cfg)
    assert result.action == SignalAction.BUY


def test_regime_selected_picks_only_the_strategy_that_prefers_current_regime():
    signals = [
        _signal("trend", SignalAction.BUY, 0.7, regime=MarketRegime.TRENDING_UP),
        _signal("mean-rev", SignalAction.SELL, 0.9, regime=MarketRegime.SIDEWAYS),
    ]
    cfg = EnsembleConfig(
        method=AggregationMethod.REGIME_SELECTED,
        strategy_regime_preferences={
            "trend": (MarketRegime.TRENDING_UP,),
            "mean-rev": (MarketRegime.SIDEWAYS,),
        },
    )
    result = aggregate(signals, regime=MarketRegime.TRENDING_UP, config=cfg)
    assert result.action == SignalAction.BUY
    assert "trend" in result.reason


def test_regime_selected_holds_when_no_strategy_prefers_current_regime():
    signals = [_signal("mean-rev", SignalAction.BUY, 0.9, regime=MarketRegime.SIDEWAYS)]
    cfg = EnsembleConfig(
        method=AggregationMethod.REGIME_SELECTED,
        strategy_regime_preferences={"mean-rev": (MarketRegime.SIDEWAYS,)},
    )
    result = aggregate(signals, regime=MarketRegime.HIGH_VOLATILITY, config=cfg)
    assert result.action == SignalAction.HOLD


def test_strategy_ranking_prefers_first_ranked_tradeable_signal():
    signals = [
        _signal("low-priority", SignalAction.SELL, 0.9),
        _signal("high-priority", SignalAction.BUY, 0.4),
    ]
    cfg = EnsembleConfig(
        method=AggregationMethod.STRATEGY_RANKING,
        strategy_ranking=("high-priority", "low-priority"),
    )
    result = aggregate(signals, regime=MarketRegime.UNKNOWN, config=cfg)
    assert result.action == SignalAction.BUY


def test_multiple_buy_signals_do_not_get_double_counted_into_certainty():
    signals = [
        _signal("a", SignalAction.BUY, 0.9),
        _signal("b", SignalAction.BUY, 0.9),
        _signal("c", SignalAction.BUY, 0.9),
    ]
    result = aggregate(
        signals,
        regime=MarketRegime.UNKNOWN,
        config=EnsembleConfig(method=AggregationMethod.CONFIDENCE_WEIGHTED),
    )
    assert result.action == SignalAction.BUY
    assert result.confidence <= 1.0


def test_ensemble_never_averages_blindly_it_uses_an_explicit_method():
    signals = [_signal("a", SignalAction.BUY, 0.5), _signal("b", SignalAction.SELL, 0.5)]
    result = aggregate(
        signals,
        regime=MarketRegime.UNKNOWN,
        config=EnsembleConfig(method=AggregationMethod.MAJORITY_VOTE),
    )
    assert result.method == AggregationMethod.MAJORITY_VOTE
    assert result.action == SignalAction.HOLD
