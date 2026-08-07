"""Standardized Forecast object and its supporting types.

The forecasting layer is an INFORMATION SOURCE, not a trader — nothing here
represents an order, a decision, or a BUY/SELL action (CLAUDE.md task
instructions, "Core Principle"). See `interface.py` for the model-adapter
contract that produces these objects, and `docs/model-selection.md` §3 for
what "confidence"/"uncertainty"/"prediction interval" do and do not mean
here — they are deliberately not the same thing and must not be conflated.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import Enum

from pydantic import BaseModel, Field, model_validator


def utcnow() -> datetime:
    return datetime.now(UTC)


class ForecastHorizon(str, Enum):
    """Supported forecast horizons. Not every model supports every horizon —
    see `ForecastModel.metadata().supported_horizons` for what a given model
    adapter actually claims, and `input_pipeline.py` for the validation that
    rejects an unsupported horizon before inference."""

    M5 = "5m"
    M15 = "15m"
    M30 = "30m"
    H1 = "1h"
    H4 = "4h"
    D1 = "1d"

    @property
    def seconds(self) -> int:
        return {
            ForecastHorizon.M5: 5 * 60,
            ForecastHorizon.M15: 15 * 60,
            ForecastHorizon.M30: 30 * 60,
            ForecastHorizon.H1: 60 * 60,
            ForecastHorizon.H4: 4 * 60 * 60,
            ForecastHorizon.D1: 24 * 60 * 60,
        }[self]


class ForecastDirection(str, Enum):
    """The forecast's implied price direction over the horizon. This is a
    deterministic derivation from the point forecast (predicted > / < / ==
    last observed close) — it is NOT a model-native "probability of going
    up" unless the specific model adapter's metadata says it provides one
    (see `ForecastMetadata.provides_direction_probability`)."""

    UP = "up"
    DOWN = "down"
    FLAT = "flat"


class ForecastStatus(str, Enum):
    """Outcome of a forecast request. A REJECTED forecast carries no
    prediction — see `warnings` for why. Callers (Strategy Engine, forecast
    filter, dashboard) must check this before reading `predicted_values`."""

    SUCCESS = "success"
    REJECTED_DATA_QUALITY = "rejected_data_quality"
    REJECTED_UNSUPPORTED_HORIZON = "rejected_unsupported_horizon"
    ERROR = "error"


class PredictionInterval(BaseModel):
    """A single quantile-based prediction interval for one forecast step.

    This is a genuine statistical prediction interval ONLY when the
    underlying model natively produces quantiles (see
    `ForecastMetadata.provides_quantiles`) — for baseline models without a
    native uncertainty estimate, `lower`/`upper` are heuristically widened
    naive bounds and `is_model_native` is False. Never presented to a user
    as a calibrated confidence interval when `is_model_native` is False."""

    model_config = {"frozen": True}

    quantile_low: float = Field(description="e.g. 0.1 for a 10th-percentile bound")
    quantile_high: float = Field(description="e.g. 0.9 for a 90th-percentile bound")
    lower: float
    upper: float
    is_model_native: bool


class ForecastStep(BaseModel):
    """One predicted point in the horizon (e.g. step 3 of 12 for a 1h-horizon,
    5m-resolution forecast)."""

    model_config = {"frozen": True}

    step_index: int
    target_time: datetime
    predicted_value: float
    interval: PredictionInterval | None = None


class ForecastMetadata(BaseModel):
    """What the producing model adapter actually claims to provide — used by
    consumers (filter, dashboard, evaluation) to avoid treating a
    non-existent capability as present. See docs/model-selection.md."""

    model_config = {"frozen": True}

    model_id: str
    model_version: str
    model_library_version: str
    supported_horizons: tuple[ForecastHorizon, ...]
    provides_quantiles: bool
    provides_direction_probability: bool
    is_baseline: bool
    required_context_length: int
    hardware: str = "cpu"


class Forecast(BaseModel):
    """The standardized output of any `ForecastModel.forecast()` call.

    Distinguish deliberately (docs/model-selection.md, CLAUDE.md task
    instructions "IMPORTANT" section):
    - `predicted_values`/`steps`: the point PREDICTION.
    - `steps[i].interval`: the PREDICTION INTERVAL (a range), not a
      probability and not "confidence" unless `metadata.provides_quantiles`.
    - `expected_return_pct`: derived from the point prediction, not a
      guarantee.
    - `direction`: derived deterministically from the point prediction,
      never a model-native "probability of going up" unless
      `metadata.provides_direction_probability` is True (Chronos-Bolt does
      not provide this — see docs/model-selection.md).
    - `uncertainty_score`: a single scalar summarizing prediction-interval
      width relative to price (wider interval => higher score) — a
      DISPERSION measure, not a probability and not "confidence".
    """

    model_config = {"frozen": True}

    forecast_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    market: str
    generated_at: datetime = Field(default_factory=utcnow)
    horizon: ForecastHorizon
    status: ForecastStatus

    steps: tuple[ForecastStep, ...] = ()
    last_observed_value: float | None = None
    expected_return_pct: float | None = None
    direction: ForecastDirection | None = None
    uncertainty_score: float | None = None

    model: ForecastMetadata
    input_data_timestamp: datetime | None = None
    feature_version: str = "v1"
    inference_latency_ms: float | None = None

    warnings: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _success_has_steps(self) -> Forecast:
        if self.status == ForecastStatus.SUCCESS and not self.steps:
            raise ValueError("a SUCCESS forecast must have at least one step")
        if self.status != ForecastStatus.SUCCESS and self.steps:
            raise ValueError("a non-SUCCESS forecast must not carry prediction steps")
        return self
