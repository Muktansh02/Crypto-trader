from __future__ import annotations

from app.domain.position import flat_position
from app.domain.signal import SignalAction
from app.strategies.base import StrategyContext, build_config
from app.strategies.market_types import Timeframe
from app.strategies.trend_following import TrendFollowingStrategy
from tests.fixtures.sample_candles import trending_candles, window_from


def _make_strategy(cls, **overrides):
    config = build_config(
        cls.parameter_specs(),
        strategy_id=cls.STRATEGY_ID,
        strategy_version="v1",
        overrides=overrides,
    )
    strategy = cls(config)
    strategy.initialize()
    return strategy


def test_strategy_holds_during_warmup_never_trades_on_incomplete_indicators():
    strategy = _make_strategy(TrendFollowingStrategy)
    candles = trending_candles(20)  # well under min_history_candles=60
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
    assert "warm-up" in signal.reason or "NOT_READY" in signal.reason


def test_strategy_can_trade_once_warmup_satisfied():
    strategy = _make_strategy(TrendFollowingStrategy)
    candles = trending_candles(120, drift_pct=1.5, seed=99)
    window = window_from(candles)
    features = strategy.calculate_features(window)
    assert len(features.candles) >= strategy.min_history_candles
    assert features.is_ready("ema_fast", "ema_slow", "adx", "atr")
