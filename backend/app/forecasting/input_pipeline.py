"""Input pipeline: Market Data -> Validation -> Time Alignment -> Feature
Preparation -> Forecast Input.

Structural look-ahead protection already comes for free from
`app.strategies.market_types.MarketDataWindow` (a window cannot be
constructed with a candle closing after `as_of`, and candles must be
strictly increasing in `open_time`) — see
`app.forecasting.market_data_adapter`. This module adds the checks that
construction alone does not cover: regular timeframe spacing (gap
detection), sufficient history for the requested horizon, and freshness.

No raw exchange response may reach a `ForecastModel` — only a
`ForecastInput` built here.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum

from app.forecasting.interface import ForecastValidationError
from app.forecasting.schema import ForecastHorizon
from app.strategies.market_types import MarketDataWindow


class InputValidationIssue(str, Enum):
    EMPTY_WINDOW = "EMPTY_WINDOW"
    INSUFFICIENT_HISTORY = "INSUFFICIENT_HISTORY"
    STALE_DATA = "STALE_DATA"
    IRREGULAR_SPACING = "IRREGULAR_SPACING"
    UNSUPPORTED_HORIZON = "UNSUPPORTED_HORIZON"


@dataclass(frozen=True)
class ForecastInput:
    """Validated, prepared input ready for a `ForecastModel.forecast()`
    call. `context_values` is the closing-price series in chronological
    order, ending at (and including) the last candle in `window`."""

    window: MarketDataWindow
    context_values: tuple[float, ...]
    context_timestamps: tuple[datetime, ...]
    feature_version: str = "v1"


def check_regular_spacing(window: MarketDataWindow) -> bool:
    """True if every candle's `open_time` is exactly one timeframe interval
    after the previous one — i.e. no missing timestamps/gaps. A forecast
    model trained on regularly-sampled series (as all the candidates in
    docs/model-selection.md are) should not silently receive a series with
    a hole in it."""
    expected_step = window.timeframe.seconds
    for prev, cur in zip(window.candles, window.candles[1:], strict=False):
        actual_step = (cur.open_time - prev.open_time).total_seconds()
        if actual_step != expected_step:
            return False
    return True


def validate_and_prepare(
    window: MarketDataWindow,
    *,
    horizon: ForecastHorizon,
    supported_horizons: tuple[ForecastHorizon, ...],
    min_context_length: int,
    max_staleness_seconds: float,
) -> ForecastInput:
    """The full Validation -> Time Alignment -> Feature Preparation step.
    Raises `ForecastValidationError` (never returns a partial/best-effort
    input) on any failure — per the task instructions: "If validation
    fails: do not generate a forecast. Return an explicit error/status."
    """
    if horizon not in supported_horizons:
        raise ForecastValidationError(
            f"{InputValidationIssue.UNSUPPORTED_HORIZON.value}: "
            f"{horizon.value} not in {[h.value for h in supported_horizons]}"
        )
    if not window.candles:
        raise ForecastValidationError(f"{InputValidationIssue.EMPTY_WINDOW.value}: no candles")
    if len(window.candles) < min_context_length:
        raise ForecastValidationError(
            f"{InputValidationIssue.INSUFFICIENT_HISTORY.value}: "
            f"have {len(window.candles)}, need {min_context_length}"
        )
    if not window.is_fresh(max_staleness_seconds):
        latest = window.latest
        age = (window.as_of - latest.close_time).total_seconds() if latest else float("inf")
        raise ForecastValidationError(
            f"{InputValidationIssue.STALE_DATA.value}: latest candle is {age:.0f}s old"
        )
    if not check_regular_spacing(window):
        raise ForecastValidationError(
            f"{InputValidationIssue.IRREGULAR_SPACING.value}: "
            "gap or duplicate detected in candle open_time sequence"
        )

    return ForecastInput(
        window=window,
        context_values=tuple(c.close for c in window.candles),
        context_timestamps=tuple(c.close_time for c in window.candles),
    )
