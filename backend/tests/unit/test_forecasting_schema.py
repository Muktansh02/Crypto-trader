from __future__ import annotations

import datetime as dt

import pytest
from pydantic import ValidationError

from app.forecasting.schema import (
    Forecast,
    ForecastDirection,
    ForecastHorizon,
    ForecastMetadata,
    ForecastStatus,
    ForecastStep,
    PredictionInterval,
)

_METADATA = ForecastMetadata(
    model_id="test-model",
    model_version="1.0",
    model_library_version="n/a",
    supported_horizons=(ForecastHorizon.H1,),
    provides_quantiles=True,
    provides_direction_probability=False,
    is_baseline=False,
    required_context_length=1,
)


def _step() -> ForecastStep:
    return ForecastStep(
        step_index=0,
        target_time=dt.datetime.now(dt.UTC),
        predicted_value=100.0,
        interval=PredictionInterval(
            quantile_low=0.1, quantile_high=0.9, lower=95.0, upper=105.0, is_model_native=True
        ),
    )


def test_success_forecast_requires_at_least_one_step():
    with pytest.raises(ValidationError, match="must have at least one step"):
        Forecast(
            market="BTC-USDT",
            horizon=ForecastHorizon.H1,
            status=ForecastStatus.SUCCESS,
            steps=(),
            model=_METADATA,
        )


def test_non_success_forecast_must_not_carry_steps():
    with pytest.raises(ValidationError, match="must not carry prediction steps"):
        Forecast(
            market="BTC-USDT",
            horizon=ForecastHorizon.H1,
            status=ForecastStatus.REJECTED_DATA_QUALITY,
            steps=(_step(),),
            model=_METADATA,
        )


def test_success_forecast_with_steps_is_valid():
    forecast = Forecast(
        market="BTC-USDT",
        horizon=ForecastHorizon.H1,
        status=ForecastStatus.SUCCESS,
        steps=(_step(),),
        model=_METADATA,
    )
    assert len(forecast.steps) == 1


def test_forecast_is_frozen():
    forecast = Forecast(
        market="BTC-USDT",
        horizon=ForecastHorizon.H1,
        status=ForecastStatus.SUCCESS,
        steps=(_step(),),
        model=_METADATA,
    )
    with pytest.raises(ValidationError):
        forecast.market = "ETH-USDT"


def test_forecast_id_defaults_to_unique_uuid():
    a = Forecast(
        market="BTC-USDT",
        horizon=ForecastHorizon.H1,
        status=ForecastStatus.SUCCESS,
        steps=(_step(),),
        model=_METADATA,
    )
    b = Forecast(
        market="BTC-USDT",
        horizon=ForecastHorizon.H1,
        status=ForecastStatus.SUCCESS,
        steps=(_step(),),
        model=_METADATA,
    )
    assert a.forecast_id != b.forecast_id


def test_forecast_horizon_seconds_mapping():
    assert ForecastHorizon.M5.seconds == 300
    assert ForecastHorizon.H1.seconds == 3600
    assert ForecastHorizon.D1.seconds == 86400


@pytest.mark.parametrize(
    "direction", [ForecastDirection.UP, ForecastDirection.DOWN, ForecastDirection.FLAT]
)
def test_forecast_direction_values_round_trip(direction):
    forecast = Forecast(
        market="BTC-USDT",
        horizon=ForecastHorizon.H1,
        status=ForecastStatus.SUCCESS,
        steps=(_step(),),
        direction=direction,
        model=_METADATA,
    )
    assert forecast.direction == direction
