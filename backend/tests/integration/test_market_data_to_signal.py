"""End-to-end: RawMarketData -> FeatureCalculation -> Strategy -> Signal ->
Filters -> Ensemble, using multiple real strategy implementations together —
the full Phase 6 pipeline diagram from CLAUDE.md's task instructions.
"""

from __future__ import annotations

from app.domain.position import flat_position
from app.domain.signal import SignalAction
from app.strategies.base import StrategyContext, build_config
from app.strategies.breakout import BreakoutStrategy
from app.strategies.ensemble import AggregationMethod, EnsembleConfig, aggregate
from app.strategies.features.pipeline import compute_features, validate_market_data
from app.strategies.filters import FilterConfig, SignalFilterChain
from app.strategies.market_types import Timeframe
from app.strategies.mean_reversion import MeanReversionStrategy
from app.strategies.momentum import MomentumStrategy
from app.strategies.regime import detect_regime
from app.strategies.trend_following import TrendFollowingStrategy
from tests.fixtures.sample_candles import trending_candles, window_from


def _build(cls):
    config = build_config(cls.parameter_specs(), strategy_id=cls.STRATEGY_ID, strategy_version="v1")
    strategy = cls(config)
    strategy.initialize()
    return strategy


def test_full_pipeline_from_market_data_to_aggregated_signal():
    candles = trending_candles(150, drift_pct=1.2, volume=60, seed=55)
    window = window_from(candles)

    quality = validate_market_data(window, min_candles=60, max_staleness_seconds=1e9)
    assert quality.ok

    features = compute_features(window)
    regime = detect_regime(features).regime

    position = flat_position(window.market)
    strategies = [
        _build(TrendFollowingStrategy),
        _build(MomentumStrategy),
        _build(MeanReversionStrategy),
        _build(BreakoutStrategy),
    ]

    filter_chain = SignalFilterChain(
        FilterConfig(min_history_candles=20, max_staleness_seconds=1e9)
    )
    signals = []
    for strategy in strategies:
        context = StrategyContext(
            as_of=window.as_of,
            primary_market=window.market,
            windows={Timeframe.H1: window},
            position=position,
            config=strategy.config,
        )
        raw = strategy.generate_signal(context, features)
        filtered = filter_chain.apply(raw, window=window, features=features, position=position)
        signals.append(filtered)

    assert len(signals) == 4
    assert all(s.reason for s in signals)

    combined = aggregate(
        signals, regime=regime, config=EnsembleConfig(method=AggregationMethod.CONFIDENCE_WEIGHTED)
    )
    assert combined.action in (
        SignalAction.BUY,
        SignalAction.SELL,
        SignalAction.HOLD,
        SignalAction.CLOSE,
    )
    assert combined.contributing_signals == tuple(signals)


def test_pipeline_holds_end_to_end_on_insufficient_data():
    candles = trending_candles(5)  # far below any strategy's warm-up
    window = window_from(candles)
    features = compute_features(window)
    position = flat_position(window.market)
    strategy = _build(TrendFollowingStrategy)
    context = StrategyContext(
        as_of=window.as_of,
        primary_market=window.market,
        windows={Timeframe.H1: window},
        position=position,
        config=strategy.config,
    )
    signal = strategy.generate_signal(context, features)
    filter_chain = SignalFilterChain(
        FilterConfig(min_history_candles=60, max_staleness_seconds=1e9)
    )
    filtered = filter_chain.apply(signal, window=window, features=features, position=position)
    assert filtered.action == SignalAction.HOLD
