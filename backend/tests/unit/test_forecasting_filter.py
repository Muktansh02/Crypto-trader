from __future__ import annotations

import datetime as dt

from app.forecasting.filter import FilterVerdict, ForecastFilter, ForecastFilterConfig
from app.forecasting.schema import (
    Forecast,
    ForecastDirection,
    ForecastHorizon,
    ForecastMetadata,
    ForecastStatus,
    ForecastStep,
)

_METADATA = ForecastMetadata(
    model_id="test-model",
    model_version="1.0",
    model_library_version="n/a",
    supported_horizons=(ForecastHorizon.H1,),
    provides_quantiles=False,
    provides_direction_probability=False,
    is_baseline=True,
    required_context_length=1,
)


def _forecast(
    *,
    status=ForecastStatus.SUCCESS,
    expected_return_pct=1.0,
    direction=ForecastDirection.UP,
    uncertainty_score=None,
) -> Forecast:
    steps = (
        (ForecastStep(step_index=0, target_time=dt.datetime.now(dt.UTC), predicted_value=101.0),)
        if status == ForecastStatus.SUCCESS
        else ()
    )
    return Forecast(
        market="BTC-USDT",
        horizon=ForecastHorizon.H1,
        status=status,
        steps=steps,
        expected_return_pct=expected_return_pct,
        direction=direction,
        uncertainty_score=uncertainty_score,
        model=_METADATA,
    )


def test_filter_rejects_non_success_forecast():
    result = ForecastFilter().evaluate(_forecast(status=ForecastStatus.REJECTED_DATA_QUALITY))
    assert result.verdict == FilterVerdict.REJECT


def test_filter_passes_forecast_meeting_all_thresholds():
    filt = ForecastFilter(ForecastFilterConfig(min_expected_return_pct=0.5))
    result = filt.evaluate(_forecast(expected_return_pct=1.0, direction=ForecastDirection.UP))
    assert result.verdict == FilterVerdict.PASS


def test_filter_rejects_below_min_expected_return():
    filt = ForecastFilter(ForecastFilterConfig(min_expected_return_pct=5.0))
    result = filt.evaluate(_forecast(expected_return_pct=1.0))
    assert result.verdict == FilterVerdict.REJECT
    assert any("expected_return_pct" in r for r in result.reasons)


def test_filter_rejects_above_max_uncertainty():
    filt = ForecastFilter(ForecastFilterConfig(max_uncertainty_score=0.1))
    result = filt.evaluate(_forecast(uncertainty_score=0.5))
    assert result.verdict == FilterVerdict.REJECT
    assert any("uncertainty_score" in r for r in result.reasons)


def test_filter_neutral_on_flat_direction():
    filt = ForecastFilter(ForecastFilterConfig(min_expected_return_pct=0.0))
    result = filt.evaluate(_forecast(expected_return_pct=0.0, direction=ForecastDirection.FLAT))
    assert result.verdict == FilterVerdict.NEUTRAL


def test_filter_requires_native_quantiles_when_configured():
    filt = ForecastFilter(ForecastFilterConfig(require_model_native_quantiles=True))
    result = filt.evaluate(_forecast())  # _METADATA.provides_quantiles is False
    assert result.verdict == FilterVerdict.REJECT
    assert any("native quantiles" in r for r in result.reasons)


def test_filter_never_raises_for_a_normal_forecast():
    # sanity: exercise both PASS/NEUTRAL/REJECT code paths without exceptions
    for direction in (ForecastDirection.UP, ForecastDirection.DOWN, ForecastDirection.FLAT):
        ForecastFilter().evaluate(_forecast(direction=direction))
