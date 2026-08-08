from __future__ import annotations

import datetime as dt

import pytest

from app.forecasting.baselines import (
    BaselineForecastModel,
    drift,
    moving_average,
    naive_last_value,
    simple_exponential_smoothing,
)
from app.forecasting.market_data_adapter import to_market_data_window
from app.forecasting.schema import ForecastDirection, ForecastHorizon, ForecastStatus
from tests.unit.test_forecasting_lookahead import _domain_candles


def test_naive_last_value_repeats_last_observation():
    assert naive_last_value((1.0, 2.0, 3.0), 4) == [3.0, 3.0, 3.0, 3.0]


def test_drift_extrapolates_average_change():
    # avg change per step = (3.0 - 1.0) / 2 = 1.0
    result = drift((1.0, 2.0, 3.0), 3)
    assert result == [4.0, 5.0, 6.0]


def test_drift_falls_back_to_naive_with_single_point():
    assert drift((5.0,), 2) == [5.0, 5.0]


def test_moving_average_uses_window_tail_only():
    context = tuple(float(i) for i in range(1, 21))  # 1..20
    result = moving_average(context, 1, window=5)
    assert result == [sum(range(16, 21)) / 5]


def test_moving_average_uses_whole_context_when_shorter_than_window():
    result = moving_average((1.0, 2.0, 3.0), 1, window=20)
    assert result == [2.0]


def test_ses_converges_toward_recent_values():
    context = (10.0, 10.0, 10.0, 20.0, 20.0, 20.0)
    result = simple_exponential_smoothing(context, 1, alpha=0.9)
    assert 15.0 < result[0] < 20.0  # pulled toward the recent regime, not fully there


@pytest.mark.parametrize("baseline_id", ["naive", "drift", "moving-average", "ses"])
def test_baseline_forecast_model_full_lifecycle(baseline_id):
    candles = _domain_candles(70)
    window = to_market_data_window(candles)

    model = BaselineForecastModel(baseline_id)
    model.initialize()
    model.validate_input(window, ForecastHorizon.H1)
    prepared = model.prepare_input(window)
    forecast = model.forecast(prepared, market="BTC-USDT", horizon=ForecastHorizon.H1)

    assert forecast.status == ForecastStatus.SUCCESS
    assert len(forecast.steps) == 12  # default_steps
    assert forecast.model.is_baseline is True
    assert forecast.model.provides_quantiles is False
    assert forecast.direction in (
        ForecastDirection.UP,
        ForecastDirection.DOWN,
        ForecastDirection.FLAT,
    )
    assert model.estimate_uncertainty(prepared, ForecastHorizon.H1) is False
    assert model.health_check()["loaded"] is True

    model.shutdown()
    assert model.health_check()["loaded"] is False


def test_baseline_forecast_model_rejects_unknown_id():
    with pytest.raises(ValueError, match="unknown baseline_id"):
        BaselineForecastModel("not-a-real-baseline")


def test_baseline_naive_forecast_is_flat_direction_when_no_change():
    """A constant-price series should yield a FLAT direction, not an
    arbitrary UP/DOWN from floating-point noise."""
    base = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
    from app.domain.market import Candle as DomainCandle
    from app.domain.market import CandleInterval

    candles = [
        DomainCandle(
            exchange="mock",
            symbol="BTC-USDT",
            interval=CandleInterval.ONE_HOUR,
            open_time=base + dt.timedelta(hours=i),
            close_time=base + dt.timedelta(hours=i + 1),
            open=100.0,
            high=100.1,
            low=99.9,
            close=100.0,
            volume=1.0,
        )
        for i in range(70)
    ]
    window = to_market_data_window(candles)
    model = BaselineForecastModel("naive")
    model.initialize()
    prepared = model.prepare_input(window)
    forecast = model.forecast(prepared, market="BTC-USDT", horizon=ForecastHorizon.H1)
    assert forecast.direction == ForecastDirection.FLAT
    assert forecast.expected_return_pct == 0.0


def test_baseline_reproducibility_same_input_same_output():
    candles = _domain_candles(70)
    window = to_market_data_window(candles)
    model = BaselineForecastModel("drift")
    model.initialize()

    prepared_a = model.prepare_input(window)
    forecast_a = model.forecast(prepared_a, market="BTC-USDT", horizon=ForecastHorizon.H1)
    prepared_b = model.prepare_input(window)
    forecast_b = model.forecast(prepared_b, market="BTC-USDT", horizon=ForecastHorizon.H1)

    assert [s.predicted_value for s in forecast_a.steps] == [
        s.predicted_value for s in forecast_b.steps
    ]
    assert forecast_a.direction == forecast_b.direction
    assert forecast_a.expected_return_pct == forecast_b.expected_return_pct
