"""Forecast -> Backtesting integration (task spec §"Backtest Integration" /
§"Incremental Value Test"): reuses the Strategy Engine's own no-look-ahead
backtest runner, running the exact same candles through the strategy twice
(with and without the forecast filter) to measure incremental value.
"""

from __future__ import annotations

from app.forecasting.baselines import BaselineForecastModel
from app.forecasting.schema import ForecastHorizon
from app.forecasting.trading_evaluation import (
    ForecastAwareStrategy,
    run_incremental_value_test,
)
from app.strategies.base import build_config
from app.strategies.market_types import Timeframe
from app.strategies.trend_following import TrendFollowingStrategy
from tests.fixtures.sample_candles import trending_candles


def _fresh_strategy() -> TrendFollowingStrategy:
    cls = TrendFollowingStrategy
    config = build_config(cls.parameter_specs(), strategy_id=cls.STRATEGY_ID, strategy_version="v1")
    return cls(config)


def test_incremental_value_test_runs_baseline_and_forecast_variant_over_same_candles():
    candles = trending_candles(200, drift_pct=1.5, volume=50, seed=11)
    model = BaselineForecastModel("naive")
    model.initialize()

    result = run_incremental_value_test(
        _fresh_strategy(),
        model,
        candles,
        market=candles[0].market,
        timeframe=Timeframe.H1,
        horizon=ForecastHorizon.H1,
    )

    # Both runs must have walked the identical candle sequence — same
    # signal count is the structural proof neither run saw different data.
    assert len(result.baseline.signals) == len(result.with_forecast.signals)
    assert result.baseline.market == result.with_forecast.market == candles[0].market
    summary = result.summary()
    assert "return_delta_pct" in summary
    assert "sharpe_delta" in summary
    assert "max_drawdown_delta_pct" in summary


def test_incremental_value_test_with_forecast_never_has_more_trades_than_baseline():
    """The forecast filter can only downgrade a trade-opening signal to
    HOLD, never add a trade the strategy itself didn't propose — so the
    with_forecast run's trade count is always <= baseline's."""
    candles = trending_candles(200, drift_pct=1.5, volume=50, seed=11)

    class _AlwaysRejectModel(BaselineForecastModel):
        def forecast(self, prepared_input, *, market, horizon):
            forecast = super().forecast(prepared_input, market=market, horizon=horizon)
            return forecast.model_copy(update={"expected_return_pct": 0.0})

    model = _AlwaysRejectModel("naive")
    model.initialize()

    from app.forecasting.filter import ForecastFilterConfig

    result = run_incremental_value_test(
        _fresh_strategy(),
        model,
        candles,
        market=candles[0].market,
        timeframe=Timeframe.H1,
        horizon=ForecastHorizon.H1,
        filter_config=ForecastFilterConfig(min_expected_return_pct=999.0),  # always REJECT
    )
    assert result.with_forecast.metrics.trade_count <= result.baseline.metrics.trade_count


def test_forecast_aware_strategy_wraps_reference_strategy_end_to_end():
    """Sanity check that `ForecastAwareStrategy` itself (not just the
    harness) can drive a real reference strategy through a real
    no-look-ahead backtest without error."""
    from app.strategies.backtest import run_backtest

    candles = trending_candles(150, drift_pct=1.5, volume=50, seed=11)
    model = BaselineForecastModel("drift")
    model.initialize()
    wrapped = ForecastAwareStrategy(_fresh_strategy(), model, horizon=ForecastHorizon.H1)

    result = run_backtest(wrapped, candles, market=candles[0].market, timeframe=Timeframe.H1)
    assert result.strategy_id == TrendFollowingStrategy.STRATEGY_ID
    assert "forecast" in result.strategy_version
