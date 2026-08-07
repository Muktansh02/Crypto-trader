from __future__ import annotations

from app.domain.position import PositionSide, PositionState, flat_position
from app.domain.signal import MarketRegime, Signal, SignalAction, SignalStrength
from app.strategies.features.pipeline import compute_features
from app.strategies.filters import FilterConfig, SignalFilterChain
from tests.fixtures.sample_candles import trending_candles, window_from


def _buy_signal(
    window, *, confidence=0.8, regime=MarketRegime.TRENDING_UP, entry=None, stop=None, target=None
) -> Signal:
    close = window.candles[-1].close
    return Signal(
        timestamp=window.as_of,
        market=window.market,
        timeframe=window.timeframe,
        strategy_id="trend-following",
        strategy_version="v1",
        action=SignalAction.BUY,
        strength=SignalStrength(strength=0.7, model_confidence=confidence),
        entry_zone=entry or (close * 0.999, close * 1.001),
        stop_loss=stop,
        take_profit=target,
        regime=regime,
        reason="test buy",
        data_timestamp=window.candles[-1].close_time,
    )


def test_filter_downgrades_low_confidence_to_hold():
    candles = trending_candles(60)
    window = window_from(candles)
    features = compute_features(window)
    chain = SignalFilterChain(
        FilterConfig(min_confidence=0.9, min_history_candles=20, max_staleness_seconds=1e9)
    )
    signal = _buy_signal(window, confidence=0.5)
    result = chain.apply(
        signal, window=window, features=features, position=flat_position(window.market)
    )
    assert result.action == SignalAction.HOLD
    assert "LOW_CONFIDENCE" in result.reason


def test_filter_data_quality_gate_blocks_insufficient_history():
    candles = trending_candles(10)
    window = window_from(candles)
    features = compute_features(window)
    chain = SignalFilterChain(FilterConfig(min_history_candles=50, max_staleness_seconds=1e9))
    signal = _buy_signal(window)
    result = chain.apply(
        signal, window=window, features=features, position=flat_position(window.market)
    )
    assert result.action == SignalAction.HOLD
    assert "DATA_QUALITY_FAILURE" in result.reason


def test_filter_regime_incompatibility_blocks_signal():
    candles = trending_candles(60)
    window = window_from(candles)
    features = compute_features(window)
    chain = SignalFilterChain(
        FilterConfig(
            compatible_regimes=(MarketRegime.SIDEWAYS,),
            min_history_candles=20,
            max_staleness_seconds=1e9,
        )
    )
    signal = _buy_signal(window, regime=MarketRegime.TRENDING_UP)
    result = chain.apply(
        signal, window=window, features=features, position=flat_position(window.market)
    )
    assert result.action == SignalAction.HOLD
    assert "REGIME_INCOMPATIBLE" in result.reason


def test_filter_min_reward_risk_blocks_poor_setup():
    candles = trending_candles(60)
    window = window_from(candles)
    features = compute_features(window)
    close = window.candles[-1].close
    chain = SignalFilterChain(
        FilterConfig(min_reward_risk_ratio=3.0, min_history_candles=20, max_staleness_seconds=1e9)
    )
    signal = _buy_signal(window, stop=close * 0.99, target=close * 1.005)  # poor RR
    result = chain.apply(
        signal, window=window, features=features, position=flat_position(window.market)
    )
    assert result.action == SignalAction.HOLD
    assert "LOW_REWARD_RISK" in result.reason


def test_filter_cooldown_blocks_rapid_repeat_signal():
    candles = trending_candles(60)
    window = window_from(candles)
    features = compute_features(window)
    chain = SignalFilterChain(
        FilterConfig(cooldown_seconds=999999, min_history_candles=20, max_staleness_seconds=1e9)
    )
    first = chain.apply(
        _buy_signal(window), window=window, features=features, position=flat_position(window.market)
    )
    assert first.action == SignalAction.BUY
    second = chain.apply(
        _buy_signal(window), window=window, features=features, position=flat_position(window.market)
    )
    assert second.action == SignalAction.HOLD
    assert "COOLDOWN_ACTIVE" in second.reason


def test_filter_deduplicates_identical_fingerprint_within_same_minute():
    candles = trending_candles(60)
    window = window_from(candles)
    features = compute_features(window)
    chain = SignalFilterChain(FilterConfig(min_history_candles=20, max_staleness_seconds=1e9))
    first = chain.apply(
        _buy_signal(window), window=window, features=features, position=flat_position(window.market)
    )
    duplicate = _buy_signal(window)
    result = chain.apply(
        duplicate, window=window, features=features, position=flat_position(window.market)
    )
    assert first.action == SignalAction.BUY
    assert result.action == SignalAction.HOLD
    assert "DUPLICATE_SIGNAL" in result.reason


def test_filter_position_awareness_blocks_buy_when_already_long():
    candles = trending_candles(60)
    window = window_from(candles)
    features = compute_features(window)
    chain = SignalFilterChain(FilterConfig(min_history_candles=20, max_staleness_seconds=1e9))
    long_position = PositionState(
        market=window.market,
        side=PositionSide.LONG,
        quantity=1.0,
        average_entry_price=window.candles[-1].close,
        allocated_fraction=1.0,
    )
    result = chain.apply(
        _buy_signal(window), window=window, features=features, position=long_position
    )
    assert result.action == SignalAction.HOLD
    assert "POSITION_INELIGIBLE" in result.reason


def test_filter_low_liquidity_blocks_thin_volume():
    candles = trending_candles(60, volume=0.01)
    window = window_from(candles)
    features = compute_features(window)
    chain = SignalFilterChain(
        FilterConfig(min_liquidity_volume=1000.0, min_history_candles=20, max_staleness_seconds=1e9)
    )
    result = chain.apply(
        _buy_signal(window), window=window, features=features, position=flat_position(window.market)
    )
    assert result.action == SignalAction.HOLD
    assert "LOW_LIQUIDITY" in result.reason


def test_hold_signals_pass_through_unfiltered_when_data_quality_ok():
    candles = trending_candles(60)
    window = window_from(candles)
    features = compute_features(window)
    chain = SignalFilterChain(
        FilterConfig(min_confidence=0.99, min_history_candles=20, max_staleness_seconds=1e9)
    )
    hold = Signal(
        timestamp=window.as_of,
        market=window.market,
        timeframe=window.timeframe,
        strategy_id="x",
        strategy_version="v1",
        action=SignalAction.HOLD,
        strength=SignalStrength(strength=0.0, model_confidence=0.0),
        reason="already hold",
        data_timestamp=window.candles[-1].close_time,
    )
    result = chain.apply(
        hold, window=window, features=features, position=flat_position(window.market)
    )
    assert result.action == SignalAction.HOLD
    assert result.reason == "already hold"
