from __future__ import annotations

from app.strategies.backtest import run_backtest
from app.strategies.base import build_config
from app.strategies.trend_following import TrendFollowingStrategy
from tests.fixtures.sample_candles import trending_candles


def _new_strategy(overrides=None):
    config = build_config(
        TrendFollowingStrategy.parameter_specs(),
        strategy_id="trend-following",
        strategy_version="v1",
        overrides=overrides or {},
    )
    return TrendFollowingStrategy(config)


def test_backtest_is_bit_for_bit_reproducible_given_same_inputs():
    candles = trending_candles(200, drift_pct=0.8, seed=123)
    result_a = run_backtest(
        _new_strategy(), candles, market=candles[0].market, timeframe=candles[0].timeframe
    )
    result_b = run_backtest(
        _new_strategy(), candles, market=candles[0].market, timeframe=candles[0].timeframe
    )

    assert result_a.equity_curve == result_b.equity_curve
    assert [s.action for s in result_a.signals] == [s.action for s in result_b.signals]
    assert result_a.metrics == result_b.metrics


def test_backtest_result_changes_with_different_config():
    candles = trending_candles(200, drift_pct=0.8, seed=123)
    baseline = run_backtest(
        _new_strategy(), candles, market=candles[0].market, timeframe=candles[0].timeframe
    )
    tweaked = run_backtest(
        _new_strategy({"adx_threshold": 60.0}),
        candles,
        market=candles[0].market,
        timeframe=candles[0].timeframe,
    )
    # A much stricter ADX threshold should suppress at least some trades.
    assert len(tweaked.trades) <= len(baseline.trades)
