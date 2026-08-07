"""Unit tests for `ChronosBoltForecastModel`.

This session's sandbox blocks `huggingface.co` at the network-egress
policy level (verified during development — see docs/model-selection.md
§9), so a real end-to-end weight download cannot run here. These tests
therefore:
  1. Verify the adapter's OWN logic (schema construction, direction/
     uncertainty derivation, horizon-to-steps math) against a mocked
     pipeline whose `predict_quantiles` call shape was verified against
     the actually-installed `chronos-forecasting==2.3.1` package during
     development (see `chronos_model.py`'s module docstring).
  2. Verify `initialize()` fails cleanly (a catchable `RuntimeError`,
     never an uncaught crash) when the underlying library can't load —
     covering both "package not installed" and "network/weights
     unavailable" (task spec's "Model initialization failure" failure
     test).
"""

from __future__ import annotations

import datetime as dt
import math
from unittest.mock import MagicMock

import pytest

from app.domain.market import Candle as DomainCandle
from app.domain.market import CandleInterval
from app.forecasting.chronos_model import ChronosBoltForecastModel
from app.forecasting.interface import ForecastValidationError
from app.forecasting.market_data_adapter import to_market_data_window
from app.forecasting.schema import ForecastDirection, ForecastHorizon, ForecastStatus

torch = pytest.importorskip("torch", reason="torch not installed in this environment")
pytest.importorskip("chronos", reason="chronos-forecasting not installed in this environment")


def _candles(n: int = 80) -> list[DomainCandle]:
    base = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
    out = []
    price = 50_000.0
    for i in range(n):
        price *= 1 + 0.001 * math.sin(i / 5)
        open_t = base + dt.timedelta(hours=i)
        out.append(
            DomainCandle(
                exchange="mock",
                symbol="BTC-USDT",
                interval=CandleInterval.ONE_HOUR,
                open_time=open_t,
                close_time=open_t + dt.timedelta(hours=1),
                open=price,
                high=price * 1.001,
                low=price * 0.999,
                close=price,
                volume=1.0,
            )
        )
    return out


def _mocked_model(quantile_rows: list[list[float]]) -> ChronosBoltForecastModel:
    model = ChronosBoltForecastModel()
    fake_pipeline = MagicMock()
    tensor = torch.tensor([quantile_rows])
    fake_pipeline.predict_quantiles.return_value = (tensor, torch.zeros(1, len(quantile_rows)))
    model._pipeline = fake_pipeline  # noqa: SLF001 - test seam, documented adapter internals
    return model


def test_forecast_with_mocked_pipeline_produces_valid_schema():
    candles = _candles()
    window = to_market_data_window(candles)
    last_close = float(candles[-1].close)

    # 4 steps (H4 at H1 resolution), quantiles [0.1, 0.5, 0.9] all above last_close
    quantile_rows = [[last_close * 0.98, last_close * 1.01, last_close * 1.03]] * 4
    model = _mocked_model(quantile_rows)

    model.validate_input(window, ForecastHorizon.H4)
    prepared = model.prepare_input(window)
    forecast = model.forecast(prepared, market="BTC-USDT", horizon=ForecastHorizon.H4)

    assert forecast.status == ForecastStatus.SUCCESS
    assert len(forecast.steps) == 4
    assert forecast.direction == ForecastDirection.UP
    assert forecast.expected_return_pct == pytest.approx(1.0, abs=0.01)
    assert forecast.uncertainty_score == pytest.approx(0.05, abs=0.001)
    assert forecast.model.provides_quantiles is True
    assert forecast.model.is_baseline is False
    assert forecast.steps[0].interval is not None
    assert forecast.steps[0].interval.is_model_native is True
    assert forecast.inference_latency_ms is not None
    assert forecast.inference_latency_ms >= 0


def test_forecast_direction_down_when_median_below_last_close():
    candles = _candles()
    window = to_market_data_window(candles)
    last_close = float(candles[-1].close)
    quantile_rows = [[last_close * 0.9, last_close * 0.95, last_close * 0.99]] * 4
    model = _mocked_model(quantile_rows)
    prepared = model.prepare_input(window)
    forecast = model.forecast(prepared, market="BTC-USDT", horizon=ForecastHorizon.H4)
    assert forecast.direction == ForecastDirection.DOWN


def test_validate_input_rejects_horizon_not_a_multiple_of_timeframe():
    candles = _candles()
    window = to_market_data_window(candles)
    model = ChronosBoltForecastModel()
    with pytest.raises(ForecastValidationError, match="UNSUPPORTED_HORIZON"):
        model.validate_input(window, ForecastHorizon.M5)  # 5m horizon, 1h candles


def test_validate_input_rejects_insufficient_context():
    candles = _candles(10)  # fewer than the model's required minimum
    window = to_market_data_window(candles)
    model = ChronosBoltForecastModel()
    with pytest.raises(ForecastValidationError, match="INSUFFICIENT_HISTORY"):
        model.validate_input(window, ForecastHorizon.H1)


def test_initialize_raises_clean_runtime_error_when_library_missing(monkeypatch):
    import builtins

    real_import = builtins.__import__

    def _fake_import(name, *args, **kwargs):
        if name == "chronos":
            raise ImportError("simulated: chronos-forecasting not installed")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _fake_import)
    model = ChronosBoltForecastModel()
    with pytest.raises(RuntimeError, match="chronos-forecasting is not installed"):
        model.initialize()
    assert model.health_check()["loaded"] is False


def test_initialize_raises_clean_runtime_error_on_weight_download_failure(monkeypatch):
    import chronos

    def _raise_oserror(*args, **kwargs):
        raise OSError("simulated: network unreachable")

    monkeypatch.setattr(
        chronos.ChronosBoltPipeline, "from_pretrained", staticmethod(_raise_oserror)
    )
    model = ChronosBoltForecastModel()
    with pytest.raises(RuntimeError, match="failed to load"):
        model.initialize()
    assert model.health_check()["loaded"] is False


def test_metadata_available_without_loading_model():
    model = ChronosBoltForecastModel()
    metadata = model.metadata()
    assert metadata.model_id == "chronos-bolt-small"
    assert metadata.provides_quantiles is True
    assert model.health_check()["loaded"] is False


def test_shutdown_clears_pipeline():
    model = _mocked_model([[1.0, 2.0, 3.0]])
    assert model.health_check()["loaded"] is True
    model.shutdown()
    assert model.health_check()["loaded"] is False


def test_reproducibility_same_mocked_input_same_output():
    """Given identical input (same window, same underlying model output),
    the adapter's transformation into a `Forecast` must be reproducible."""
    candles = _candles()
    window = to_market_data_window(candles)
    last_close = float(candles[-1].close)
    quantile_rows = [[last_close * 0.99, last_close * 1.0, last_close * 1.01]]  # H1 = 1 step

    forecast_a = _mocked_model(quantile_rows).forecast(
        _mocked_model(quantile_rows).prepare_input(window),
        market="BTC-USDT",
        horizon=ForecastHorizon.H1,
    )
    forecast_b = _mocked_model(quantile_rows).forecast(
        _mocked_model(quantile_rows).prepare_input(window),
        market="BTC-USDT",
        horizon=ForecastHorizon.H1,
    )
    assert [s.predicted_value for s in forecast_a.steps] == [
        s.predicted_value for s in forecast_b.steps
    ]
    assert forecast_a.direction == forecast_b.direction
    assert forecast_a.expected_return_pct == forecast_b.expected_return_pct
