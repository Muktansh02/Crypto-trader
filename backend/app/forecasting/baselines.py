"""Statistical baseline forecasters.

Per the task instructions: "A forecasting model must NEVER be evaluated in
isolation" — these are the mandatory comparison points for any ML model
(see `evaluation.py`/`trading_evaluation.py`). Implemented as plain,
deterministic functions (no extra dependency) rather than pulled from a
stats library, so behavior is fully inspectable and reproducible.

Each is also wrapped as a `ForecastModel` (`BaselineForecastModel`) so the
registry, filter, caching, and dashboard can treat a baseline exactly like
any other model — the only thing that makes it a "baseline" is
`metadata().is_baseline`.
"""

from __future__ import annotations

import time
from collections.abc import Callable

from app.forecasting.input_pipeline import ForecastInput, validate_and_prepare
from app.forecasting.interface import ForecastModel, ForecastValidationError
from app.forecasting.schema import (
    Forecast,
    ForecastDirection,
    ForecastHorizon,
    ForecastMetadata,
)
from app.strategies.market_types import MarketDataWindow

_ALL_HORIZONS: tuple[ForecastHorizon, ...] = tuple(ForecastHorizon)


def naive_last_value(context: tuple[float, ...], steps: int) -> list[float]:
    """Forecast = last observed value, repeated for every step."""
    last = context[-1]
    return [last] * steps


def drift(context: tuple[float, ...], steps: int) -> list[float]:
    """Naive plus a linear extrapolation of the average historical
    per-step change (classic "drift method")."""
    if len(context) < 2:
        return naive_last_value(context, steps)
    last = context[-1]
    avg_change = (context[-1] - context[0]) / (len(context) - 1)
    return [last + avg_change * step for step in range(1, steps + 1)]


def moving_average(context: tuple[float, ...], steps: int, *, window: int = 20) -> list[float]:
    """Forecast = mean of the last `window` observed values, repeated."""
    tail = context[-window:] if len(context) >= window else context
    avg = sum(tail) / len(tail)
    return [avg] * steps


def simple_exponential_smoothing(
    context: tuple[float, ...], steps: int, *, alpha: float = 0.3
) -> list[float]:
    """Single-parameter exponential smoothing; forecast is the final
    smoothed level, repeated across the horizon (SES has no trend
    component, matching its textbook definition)."""
    level = context[0]
    for value in context[1:]:
        level = alpha * value + (1 - alpha) * level
    return [level] * steps


_BASELINE_FUNCS: dict[str, Callable[..., list[float]]] = {
    "naive": naive_last_value,
    "drift": drift,
    "moving-average": moving_average,
    "ses": simple_exponential_smoothing,
}


class BaselineForecastModel(ForecastModel):
    """Wraps one of the baseline functions above as a `ForecastModel`, so
    it can be registered, cached, and compared through the same machinery
    as a real ML model."""

    def __init__(self, baseline_id: str, *, default_steps: int = 12) -> None:
        if baseline_id not in _BASELINE_FUNCS:
            raise ValueError(f"unknown baseline_id {baseline_id!r}: {list(_BASELINE_FUNCS)}")
        self._baseline_id = baseline_id
        self._fn = _BASELINE_FUNCS[baseline_id]
        self._default_steps = default_steps
        self._loaded = False

    def initialize(self) -> None:
        self._loaded = True

    def validate_input(self, window: MarketDataWindow, horizon: ForecastHorizon) -> None:
        min_context = 2 if self._baseline_id == "drift" else 1
        try:
            validate_and_prepare(
                window,
                horizon=horizon,
                supported_horizons=_ALL_HORIZONS,
                min_context_length=min_context,
                max_staleness_seconds=float("inf"),
            )
        except ForecastValidationError:
            raise

    def prepare_input(self, window: MarketDataWindow) -> ForecastInput:
        return validate_and_prepare(
            window,
            horizon=ForecastHorizon.H1,
            supported_horizons=_ALL_HORIZONS,
            min_context_length=1,
            max_staleness_seconds=float("inf"),
        )

    def forecast(
        self, prepared_input: object, *, market: str, horizon: ForecastHorizon
    ) -> Forecast:
        assert isinstance(prepared_input, ForecastInput)
        start = time.monotonic()
        steps = self._default_steps
        values = self._fn(prepared_input.context_values, steps)
        latency_ms = (time.monotonic() - start) * 1000

        return build_point_forecast(
            market=market,
            horizon=horizon,
            values=values,
            last_close=prepared_input.context_values[-1],
            input_timestamps=prepared_input.context_timestamps,
            step_seconds=horizon.seconds // steps if steps else horizon.seconds,
            model=self.metadata(),
            inference_latency_ms=latency_ms,
        )

    def estimate_uncertainty(self, prepared_input: object, horizon: ForecastHorizon) -> bool:
        return False

    def health_check(self) -> dict[str, object]:
        return {"loaded": self._loaded, "healthy": True, "model_id": self.metadata().model_id}

    def metadata(self) -> ForecastMetadata:
        return ForecastMetadata(
            model_id=f"baseline-{self._baseline_id}",
            model_version="1.0.0",
            model_library_version="n/a",
            supported_horizons=_ALL_HORIZONS,
            provides_quantiles=False,
            provides_direction_probability=False,
            is_baseline=True,
            required_context_length=2 if self._baseline_id == "drift" else 1,
        )

    def shutdown(self) -> None:
        self._loaded = False


def build_point_forecast(
    *,
    market: str,
    horizon: ForecastHorizon,
    values: list[float],
    last_close: float,
    input_timestamps: tuple,
    step_seconds: int,
    model: ForecastMetadata,
    inference_latency_ms: float,
) -> Forecast:
    """Shared helper: turn a plain list of point predictions into a
    standardized `Forecast` with derived `direction`/`expected_return_pct`.
    Used by baselines directly; the Chronos adapter builds its own steps
    (with genuine quantile intervals) but reuses the direction/return
    derivation logic pattern for consistency."""
    from datetime import timedelta

    from app.forecasting.schema import ForecastStatus, ForecastStep

    last_timestamp = input_timestamps[-1]
    steps = tuple(
        ForecastStep(
            step_index=i,
            target_time=last_timestamp + timedelta(seconds=step_seconds * (i + 1)),
            predicted_value=v,
        )
        for i, v in enumerate(values)
    )
    final_value = values[-1]
    expected_return_pct = ((final_value - last_close) / last_close) * 100 if last_close else None
    direction = _direction_from_change(final_value, last_close)

    return Forecast(
        market=market,
        horizon=horizon,
        status=ForecastStatus.SUCCESS,
        steps=steps,
        last_observed_value=last_close,
        expected_return_pct=expected_return_pct,
        direction=direction,
        uncertainty_score=None,
        model=model,
        input_data_timestamp=last_timestamp,
        inference_latency_ms=inference_latency_ms,
    )


def _direction_from_change(
    predicted: float, last_close: float, *, flat_eps: float = 1e-9
) -> ForecastDirection:
    change = predicted - last_close
    if abs(change) <= flat_eps * max(abs(last_close), 1.0):
        return ForecastDirection.FLAT
    return ForecastDirection.UP if change > 0 else ForecastDirection.DOWN
