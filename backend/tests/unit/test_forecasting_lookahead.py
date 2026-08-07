"""LEAKAGE TESTS (task instructions, "Leakage Tests"): explicitly inject
future information into the forecasting input pipeline and prove it is
rejected.

At time T, model input must contain ONLY data available at or before T:
- No future candles: `MarketDataWindow` construction itself refuses a
  candle closing after `as_of` (structural, tested in
  `tests/unit/test_lookahead.py` already for the Strategy Engine; retested
  here from the forecasting layer's own entry point,
  `market_data_adapter.to_market_data_window`, to prove the same guarantee
  holds through this module's specific construction path).
- No future normalization/scaling/labels/feature calculation: the
  forecasting input pipeline (`input_pipeline.validate_and_prepare`) only
  ever reads `window.candles`, which is itself structurally bounded to
  <= `as_of` — there is no separate feature-calculation step here that
  could reach outside the window (unlike the Strategy Engine's indicator
  pipeline, this layer passes the raw closing-price series straight
  through to the model).
"""

from __future__ import annotations

import datetime as dt

import pytest
from pydantic import ValidationError

from app.domain.market import Candle as DomainCandle
from app.domain.market import CandleInterval
from app.forecasting.input_pipeline import validate_and_prepare
from app.forecasting.interface import ForecastValidationError
from app.forecasting.market_data_adapter import to_market_data_window
from app.forecasting.schema import ForecastHorizon

_ALL_HORIZONS = tuple(ForecastHorizon)


def _domain_candles(n: int, *, start: dt.datetime | None = None) -> list[DomainCandle]:
    base = start or dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
    out = []
    price = 100.0
    for i in range(n):
        open_t = base + dt.timedelta(hours=i)
        price *= 1.001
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


def test_to_market_data_window_rejects_a_future_candle_relative_to_as_of():
    """Example from the task spec: "At T: Input contains candle T+1.
    Expected: FAIL VALIDATION."""
    candles = _domain_candles(10)
    with pytest.raises(ValidationError, match="look-ahead"):
        to_market_data_window(candles, as_of=candles[-2].close_time)


def test_to_market_data_window_rejects_non_monotonic_future_insertion():
    """A future candle spliced into the middle of an otherwise-valid,
    already-past window must also be rejected — not just a future candle
    appended at the end."""
    candles = _domain_candles(10)
    future_candle = _domain_candles(1, start=candles[-1].close_time + dt.timedelta(hours=5))[0]
    tampered = [*candles[:5], future_candle, *candles[5:]]
    with pytest.raises((ValidationError, ValueError)):
        to_market_data_window(tampered, as_of=candles[-1].close_time)


def test_validate_and_prepare_rejects_gap_in_candle_sequence():
    """No missing timestamps: a hole in the regular timeframe spacing must
    fail validation rather than silently forecasting over a gap."""
    candles = _domain_candles(70)
    with_gap = [*candles[:30], *candles[35:]]  # remove candles 30-34
    window = to_market_data_window(with_gap)
    with pytest.raises(ForecastValidationError, match="IRREGULAR_SPACING"):
        validate_and_prepare(
            window,
            horizon=ForecastHorizon.H1,
            supported_horizons=_ALL_HORIZONS,
            min_context_length=1,
            max_staleness_seconds=float("inf"),
        )


def test_validate_and_prepare_rejects_duplicate_timestamp():
    candles = _domain_candles(70)
    duplicated = [*candles[:30], candles[29], *candles[30:]]
    with pytest.raises((ValidationError, ValueError)):
        to_market_data_window(duplicated)


def test_validate_and_prepare_context_never_extends_past_as_of():
    """The prepared `ForecastInput.context_timestamps` must never contain a
    timestamp after the window's `as_of` — the direct, positive-side
    assertion complementing the rejection tests above."""
    candles = _domain_candles(70)
    window = to_market_data_window(candles)
    prepared = validate_and_prepare(
        window,
        horizon=ForecastHorizon.H1,
        supported_horizons=_ALL_HORIZONS,
        min_context_length=1,
        max_staleness_seconds=float("inf"),
    )
    assert all(ts <= window.as_of for ts in prepared.context_timestamps)
    assert prepared.context_timestamps[-1] == window.as_of


def test_validate_and_prepare_rejects_insufficient_history():
    candles = _domain_candles(5)
    window = to_market_data_window(candles)
    with pytest.raises(ForecastValidationError, match="INSUFFICIENT_HISTORY"):
        validate_and_prepare(
            window,
            horizon=ForecastHorizon.H1,
            supported_horizons=_ALL_HORIZONS,
            min_context_length=64,
            max_staleness_seconds=float("inf"),
        )


def test_validate_and_prepare_rejects_stale_data():
    candles = _domain_candles(70)
    # `as_of` well after the last candle's close simulates "now" having
    # moved on without fresh data arriving — the legitimate way to trigger
    # staleness, since `as_of` may never be *before* the last candle
    # (that would be a look-ahead violation, tested separately above).
    stale_as_of = candles[-1].close_time + dt.timedelta(hours=100)
    window = to_market_data_window(candles, as_of=stale_as_of)
    with pytest.raises(ForecastValidationError, match="STALE_DATA"):
        validate_and_prepare(
            window,
            horizon=ForecastHorizon.H1,
            supported_horizons=_ALL_HORIZONS,
            min_context_length=1,
            max_staleness_seconds=1.0,  # window is much older than 1 second
        )


def test_validate_and_prepare_rejects_unsupported_horizon():
    candles = _domain_candles(70)
    window = to_market_data_window(candles)
    with pytest.raises(ForecastValidationError, match="UNSUPPORTED_HORIZON"):
        validate_and_prepare(
            window,
            horizon=ForecastHorizon.M5,
            supported_horizons=(ForecastHorizon.H1, ForecastHorizon.D1),
            min_context_length=1,
            max_staleness_seconds=float("inf"),
        )


def test_market_data_window_empty_candles_rejected_before_reaching_model():
    with pytest.raises(ValueError, match="must not be empty"):
        to_market_data_window([])
