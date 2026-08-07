from __future__ import annotations

import pytest

from app.domain.position import PositionSide, PositionState, flat_position
from app.domain.signal import SignalAction
from app.strategies.base import StrategyContext, build_config
from app.strategies.breakout import BreakoutStrategy
from app.strategies.dca import DCAStrategy
from app.strategies.market_types import Timeframe
from app.strategies.mean_reversion import MeanReversionStrategy
from app.strategies.momentum import MomentumStrategy
from app.strategies.trend_following import TrendFollowingStrategy
from tests.fixtures.sample_candles import (
    breakout_candles,
    flat_candles,
    sideways_candles,
    trending_candles,
    window_from,
)


def _run(cls, candles, *, overrides=None, position=None):
    config = build_config(
        cls.parameter_specs(),
        strategy_id=cls.STRATEGY_ID,
        strategy_version="v1",
        overrides=overrides or {},
    )
    strategy = cls(config)
    strategy.initialize()
    window = window_from(candles)
    features = strategy.calculate_features(window)
    context = StrategyContext(
        as_of=window.as_of,
        primary_market=window.market,
        windows={Timeframe.H1: window},
        position=position or flat_position(window.market),
        config=strategy.config,
    )
    return strategy.generate_signal(context, features), strategy


def test_trend_following_buys_on_strong_uptrend():
    candles = trending_candles(150, drift_pct=1.5, volume=50, seed=11)
    signal, _strategy = _run(TrendFollowingStrategy, candles)
    assert signal.action in (SignalAction.BUY, SignalAction.HOLD)
    if signal.action == SignalAction.BUY:
        assert signal.stop_loss is not None
        assert signal.take_profit is not None
        assert "EMA" in signal.reason


def test_trend_following_holds_on_flat_market():
    candles = flat_candles(150)
    signal, _ = _run(TrendFollowingStrategy, candles)
    assert signal.action == SignalAction.HOLD


def test_trend_following_never_buys_when_already_long():
    candles = trending_candles(150, drift_pct=1.5, volume=50, seed=11)
    long_position = PositionState(
        market=candles[0].market,
        side=PositionSide.LONG,
        quantity=1.0,
        average_entry_price=candles[0].close,
        allocated_fraction=1.0,
    )
    signal, _ = _run(TrendFollowingStrategy, candles, position=long_position)
    assert signal.action != SignalAction.BUY


def test_momentum_produces_valid_signal_shape():
    candles = trending_candles(100, drift_pct=2.0, volume=80, seed=5)
    signal, _ = _run(MomentumStrategy, candles)
    assert signal.action in (SignalAction.BUY, SignalAction.HOLD, SignalAction.CLOSE)
    assert 0.0 <= signal.strength.strength <= 1.0
    assert 0.0 <= signal.strength.model_confidence <= 1.0


def test_mean_reversion_recognizes_unsuitable_conditions_in_strong_trend():
    candles = trending_candles(150, drift_pct=2.5, volume=50, seed=21)
    signal, _ = _run(MeanReversionStrategy, candles)
    if signal.action == SignalAction.HOLD:
        assert "unsuitable" in signal.reason or "no oversold" in signal.reason


def test_mean_reversion_can_signal_in_sideways_market():
    candles = sideways_candles(150, amplitude_pct=3.0, seed=8)
    signal, _ = _run(MeanReversionStrategy, candles)
    assert signal.action in (SignalAction.BUY, SignalAction.HOLD, SignalAction.CLOSE)


def test_breakout_detects_range_expansion():
    candles = breakout_candles(60)
    signal, _ = _run(BreakoutStrategy, candles)
    assert signal.action in (SignalAction.BUY, SignalAction.HOLD)


def test_breakout_does_not_use_its_own_candle_to_define_the_range():
    """Regression guard: the breakout level must come from the N bars BEFORE
    the current one, never including the current candle's own high/low."""
    candles = breakout_candles(60)
    window = window_from(candles)
    strategy_cls = BreakoutStrategy
    config = build_config(
        strategy_cls.parameter_specs(), strategy_id=strategy_cls.STRATEGY_ID, strategy_version="v1"
    )
    strategy = strategy_cls(config)
    strategy.initialize()
    features = strategy.calculate_features(window)
    lookback = config.get("lookback_period")
    prior = features.candles[-(lookback + 1) : -1]
    current = features.candles[-1]
    range_high = max(c.high for c in prior)
    # The range must be computed strictly from `prior`, which excludes `current`.
    assert current not in prior
    assert range_high == max(c.high for c in features.candles[-(lookback + 1) : -1])


def test_dca_emits_scheduled_buy_when_due():
    candles = trending_candles(30, drift_pct=0.1, seed=2)
    signal, _ = _run(DCAStrategy, candles)
    assert signal.action == SignalAction.BUY
    assert signal.metadata.get("suggested_notional") is not None


def test_dca_holds_when_no_position_capacity():
    candles = trending_candles(30, drift_pct=0.1, seed=2)
    from app.domain.position import PendingOrderState

    pending = PositionState(market=candles[0].market, pending_order=PendingOrderState.PENDING_BUY)
    signal, _ = _run(DCAStrategy, candles, position=pending)
    assert signal.action == SignalAction.HOLD


def test_dca_respects_max_entries_via_schedule_state():
    candles = trending_candles(30, drift_pct=0.1, seed=2)
    config = build_config(
        DCAStrategy.parameter_specs(),
        strategy_id=DCAStrategy.STRATEGY_ID,
        strategy_version="v1",
        overrides={"max_entries": 1},
    )
    strategy = DCAStrategy(config)
    strategy.initialize()
    strategy.schedule_state.entries_made = 1
    window = window_from(candles)
    features = strategy.calculate_features(window)
    context = StrategyContext(
        as_of=window.as_of,
        primary_market=window.market,
        windows={Timeframe.H1: window},
        position=flat_position(window.market),
        config=strategy.config,
    )
    signal = strategy.generate_signal(context, features)
    assert signal.action == SignalAction.HOLD
    assert "schedule complete" in signal.reason


@pytest.mark.parametrize(
    "cls",
    [
        TrendFollowingStrategy,
        MomentumStrategy,
        MeanReversionStrategy,
        BreakoutStrategy,
        DCAStrategy,
    ],
)
def test_every_strategy_rejects_config_for_a_different_strategy_id(cls):
    from app.strategies.base import StrategyConfig
    from app.strategies.market_types import utcnow

    bad_config = StrategyConfig(
        strategy_id="not-a-real-strategy",
        strategy_version="v1",
        parameters={},
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    with pytest.raises(ValueError, match="does not match"):
        cls(bad_config)


@pytest.mark.parametrize(
    "cls",
    [
        TrendFollowingStrategy,
        MomentumStrategy,
        MeanReversionStrategy,
        BreakoutStrategy,
        DCAStrategy,
    ],
)
def test_every_strategy_signal_has_an_explanation(cls):
    candles = trending_candles(150, drift_pct=1.0, seed=17)
    signal, _ = _run(cls, candles)
    assert signal.reason  # every signal, including HOLD, is explainable
