"""`ChronosBoltForecastModel` — the selected pre-trained model adapter.

Selection rationale, license, sources, alternatives considered: see
`docs/model-selection.md`. Model: `amazon/chronos-bolt-small` (48M params,
Apache-2.0), via the `chronos-forecasting` PyPI package, run on CPU.

This is the ONLY module in `app.forecasting` that imports `chronos`/
`torch` — everything else depends only on `interface.py`/`schema.py`. If
`chronos-forecasting`/`torch` aren't installed, importing this module
raises `ImportError` at first use (inside `initialize()`), not at process
startup — the rest of the app (including every other forecasting
submodule, and the baselines) must keep working without this dependency
present, per the task's "graceful shutdown"/resource-management
requirements and so tests that don't need this model aren't forced to
pull in a multi-hundred-MB dependency.
"""

from __future__ import annotations

import time
from datetime import timedelta

from app.forecasting.input_pipeline import ForecastInput, validate_and_prepare
from app.forecasting.interface import ForecastModel, ForecastValidationError
from app.forecasting.schema import (
    Forecast,
    ForecastDirection,
    ForecastHorizon,
    ForecastMetadata,
    ForecastStatus,
    ForecastStep,
    PredictionInterval,
)
from app.strategies.market_types import MarketDataWindow

MODEL_ID = "chronos-bolt-small"
MODEL_VERSION = "amazon/chronos-bolt-small"
_HF_REPO = "amazon/chronos-bolt-small"
# huggingface_hub's default download timeout is effectively unbounded in a
# network-blocked environment (it retries rather than failing fast). A
# blocked/unreachable huggingface.co — this session's own sandbox, per
# docs/model-selection.md §9 — would otherwise hang a forecast request
# indefinitely instead of surfacing the clean RuntimeError below.
_HF_DOWNLOAD_TIMEOUT_SECONDS = "15"

_SUPPORTED_HORIZONS: tuple[ForecastHorizon, ...] = (
    ForecastHorizon.M5,
    ForecastHorizon.M15,
    ForecastHorizon.M30,
    ForecastHorizon.H1,
    ForecastHorizon.H4,
    ForecastHorizon.D1,
)
_MIN_CONTEXT_LENGTH = 64
_MAX_CONTEXT_LENGTH = 2048
_QUANTILE_LEVELS = (0.1, 0.5, 0.9)
_MAX_STALENESS_SECONDS = 3600.0


class ChronosBoltForecastModel(ForecastModel):
    def __init__(self, *, device: str = "cpu") -> None:
        self._device = device
        self._pipeline: object | None = None
        self._library_version = "unknown"

    def initialize(self) -> None:
        if self._pipeline is not None:
            return
        try:
            import chronos
            from chronos import ChronosBoltPipeline
        except ImportError as exc:  # pragma: no cover - exercised only when dep missing
            raise RuntimeError(
                "chronos-forecasting is not installed; see docs/model-selection.md "
                "for the pinned version and install instructions"
            ) from exc

        import os

        os.environ.setdefault("HF_HUB_DOWNLOAD_TIMEOUT", _HF_DOWNLOAD_TIMEOUT_SECONDS)

        self._library_version = getattr(chronos, "__version__", "unknown")
        try:
            self._pipeline = ChronosBoltPipeline.from_pretrained(
                _HF_REPO,
                device_map=self._device,
            )
        except OSError as exc:
            # Covers both "no network route to Hugging Face Hub" (this
            # platform's own sandbox: huggingface.co is blocked by the
            # session's egress policy, verified during this session's
            # development — see docs/model-selection.md §9) and a genuine
            # weight-download failure. Either way this is a model
            # initialization failure, not a crash: `health_check()` must be
            # able to report "not loaded" without the caller needing to
            # catch this themselves everywhere `initialize()` is called.
            raise RuntimeError(f"failed to load {_HF_REPO} from Hugging Face Hub: {exc}") from exc

    def validate_input(self, window: MarketDataWindow, horizon: ForecastHorizon) -> None:
        _steps_for_horizon(
            window, horizon
        )  # raises ForecastValidationError if not a clean multiple
        validate_and_prepare(
            window,
            horizon=horizon,
            supported_horizons=_SUPPORTED_HORIZONS,
            min_context_length=_MIN_CONTEXT_LENGTH,
            max_staleness_seconds=_MAX_STALENESS_SECONDS,
        )

    def prepare_input(self, window: MarketDataWindow) -> ForecastInput:
        prepared = validate_and_prepare(
            window,
            horizon=ForecastHorizon.H1,
            supported_horizons=_SUPPORTED_HORIZONS,
            min_context_length=_MIN_CONTEXT_LENGTH,
            max_staleness_seconds=_MAX_STALENESS_SECONDS,
        )
        if len(prepared.context_values) > _MAX_CONTEXT_LENGTH:
            trimmed_values = prepared.context_values[-_MAX_CONTEXT_LENGTH:]
            trimmed_timestamps = prepared.context_timestamps[-_MAX_CONTEXT_LENGTH:]
            return ForecastInput(
                window=prepared.window,
                context_values=trimmed_values,
                context_timestamps=trimmed_timestamps,
            )
        return prepared

    def forecast(
        self, prepared_input: object, *, market: str, horizon: ForecastHorizon
    ) -> Forecast:
        assert isinstance(prepared_input, ForecastInput)
        if self._pipeline is None:
            self.initialize()
        assert self._pipeline is not None

        steps = _steps_for_horizon(prepared_input.window, horizon)
        step_seconds = prepared_input.window.timeframe.seconds

        import torch

        start = time.monotonic()
        context_tensor = torch.tensor(prepared_input.context_values, dtype=torch.float32)
        quantiles, _mean = self._pipeline.predict_quantiles(  # type: ignore[attr-defined]
            [context_tensor],
            prediction_length=steps,
            quantile_levels=list(_QUANTILE_LEVELS),
        )
        latency_ms = (time.monotonic() - start) * 1000

        quantile_values = quantiles[0].tolist()  # (steps, len(_QUANTILE_LEVELS))
        low_idx, mid_idx, high_idx = 0, 1, 2

        last_close = prepared_input.context_values[-1]
        last_timestamp = prepared_input.context_timestamps[-1]

        forecast_steps = tuple(
            ForecastStep(
                step_index=i,
                target_time=last_timestamp + timedelta(seconds=step_seconds * (i + 1)),
                predicted_value=row[mid_idx],
                interval=PredictionInterval(
                    quantile_low=_QUANTILE_LEVELS[0],
                    quantile_high=_QUANTILE_LEVELS[2],
                    lower=row[low_idx],
                    upper=row[high_idx],
                    is_model_native=True,
                ),
            )
            for i, row in enumerate(quantile_values)
        )

        final_median = quantile_values[-1][mid_idx]
        expected_return_pct = (
            ((final_median - last_close) / last_close) * 100 if last_close else None
        )
        direction = _direction_from_change(final_median, last_close)
        uncertainty_score = _uncertainty_score(quantile_values, last_close)

        return Forecast(
            market=market,
            horizon=horizon,
            status=ForecastStatus.SUCCESS,
            steps=forecast_steps,
            last_observed_value=last_close,
            expected_return_pct=expected_return_pct,
            direction=direction,
            uncertainty_score=uncertainty_score,
            model=self.metadata(),
            input_data_timestamp=last_timestamp,
            inference_latency_ms=latency_ms,
        )

    def estimate_uncertainty(self, prepared_input: object, horizon: ForecastHorizon) -> bool:
        return True

    def health_check(self) -> dict[str, object]:
        return {
            "loaded": self._pipeline is not None,
            "healthy": self._pipeline is not None,
            "model_id": MODEL_ID,
            "device": self._device,
        }

    def metadata(self) -> ForecastMetadata:
        return ForecastMetadata(
            model_id=MODEL_ID,
            model_version=MODEL_VERSION,
            model_library_version=self._library_version,
            supported_horizons=_SUPPORTED_HORIZONS,
            provides_quantiles=True,
            provides_direction_probability=False,
            is_baseline=False,
            required_context_length=_MIN_CONTEXT_LENGTH,
            hardware=self._device,
        )

    def shutdown(self) -> None:
        self._pipeline = None


def _steps_for_horizon(window: MarketDataWindow, horizon: ForecastHorizon) -> int:
    step_seconds = window.timeframe.seconds
    if horizon.seconds % step_seconds != 0:
        raise ForecastValidationError(
            f"UNSUPPORTED_HORIZON: {horizon.value} is not a whole multiple of "
            f"the window's {window.timeframe.value} timeframe"
        )
    steps = horizon.seconds // step_seconds
    if steps < 1:
        raise ForecastValidationError(
            f"UNSUPPORTED_HORIZON: {horizon.value} resolves to {steps} steps at "
            f"{window.timeframe.value} resolution"
        )
    return steps


def _direction_from_change(
    predicted: float, last_close: float, *, flat_eps: float = 1e-9
) -> ForecastDirection:
    change = predicted - last_close
    if abs(change) <= flat_eps * max(abs(last_close), 1.0):
        return ForecastDirection.FLAT
    return ForecastDirection.UP if change > 0 else ForecastDirection.DOWN


def _uncertainty_score(quantile_values: list[list[float]], last_close: float) -> float | None:
    """Summarize prediction-interval width as a single dispersion score:
    mean (upper - lower) / last_close across steps. NOT a probability, NOT
    "confidence" — see `schema.py`'s `Forecast.uncertainty_score` docstring."""
    if not quantile_values or not last_close:
        return None
    widths = [row[2] - row[0] for row in quantile_values]
    return (sum(widths) / len(widths)) / abs(last_close)
