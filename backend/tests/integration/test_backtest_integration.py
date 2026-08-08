"""Integration: strategies run through the Phase 6 backtest runner end-to-end,
producing trades, an equity curve, and comparable-across-strategies metrics
(benchmarked against buy-and-hold and cash, per docs/strategy-engine.md
"Benchmarks").
"""

from __future__ import annotations

from app.strategies.backtest import (
    BacktestConfig,
    TransactionCostConfig,
    cash_benchmark_return_pct,
    run_backtest,
)
from app.strategies.base import build_config
from app.strategies.breakout import BreakoutStrategy
from app.strategies.dca import DCAStrategy
from app.strategies.mean_reversion import MeanReversionStrategy
from app.strategies.momentum import MomentumStrategy
from app.strategies.trend_following import TrendFollowingStrategy
from tests.fixtures.sample_candles import breakout_candles, sideways_candles, trending_candles


def _run(cls, candles, **cfg_kwargs):
    config = build_config(cls.parameter_specs(), strategy_id=cls.STRATEGY_ID, strategy_version="v1")
    strategy = cls(config)
    return run_backtest(
        strategy,
        candles,
        market=candles[0].market,
        timeframe=candles[0].timeframe,
        config=BacktestConfig(**cfg_kwargs) if cfg_kwargs else None,
    )


def test_trend_following_backtest_produces_valid_metrics_and_benchmark():
    candles = trending_candles(200, drift_pct=1.0, volume=80, seed=41)
    result = _run(TrendFollowingStrategy, candles)
    assert result.metrics.trade_count == len(result.trades)
    assert 0.0 <= result.metrics.win_rate <= 1.0
    assert result.metrics.max_drawdown_pct >= 0.0
    assert result.metrics.benchmark_buy_and_hold_return_pct is not None
    assert cash_benchmark_return_pct() == 0.0


def test_every_reference_strategy_can_be_backtested_without_error():
    for cls, candles in [
        (TrendFollowingStrategy, trending_candles(200, drift_pct=1.0, volume=80, seed=1)),
        (MomentumStrategy, trending_candles(150, drift_pct=1.5, volume=80, seed=2)),
        (MeanReversionStrategy, sideways_candles(180, amplitude_pct=3.0, seed=3)),
        (BreakoutStrategy, breakout_candles(80, seed=4)),
        (DCAStrategy, trending_candles(60, drift_pct=0.1, seed=5)),
    ]:
        result = _run(cls, candles)
        assert result.strategy_id == cls.STRATEGY_ID
        assert len(result.equity_curve) == len(result.equity_timestamps)
        assert len(result.signals) > 0


def test_transaction_costs_reduce_net_pnl_versus_zero_cost():
    candles = trending_candles(200, drift_pct=1.0, volume=80, seed=41)
    zero_cost = _run(
        TrendFollowingStrategy,
        candles,
        costs=TransactionCostConfig(fee_bps=0.0, slippage_bps=0.0),
    )
    realistic_cost = _run(
        TrendFollowingStrategy,
        candles,
        costs=TransactionCostConfig(fee_bps=50.0, slippage_bps=30.0),
    )
    if zero_cost.trades and realistic_cost.trades:
        assert realistic_cost.metrics.total_fees >= zero_cost.metrics.total_fees
        assert realistic_cost.metrics.total_net_pnl <= zero_cost.metrics.total_net_pnl


def test_backtest_never_evaluates_a_signal_using_data_beyond_its_bar():
    """Regression guard at the integration level: every emitted signal's
    `data_timestamp` must be strictly <= the equity-curve timestamp recorded
    for that same step."""
    candles = trending_candles(150, drift_pct=1.0, volume=60, seed=9)
    result = _run(TrendFollowingStrategy, candles)
    for signal, ts in zip(result.signals, result.equity_timestamps, strict=False):
        assert signal.data_timestamp <= ts
