"""Configurable forecast filter: PASS / REJECT / NEUTRAL.

CRITICAL BOUNDARY (CLAUDE.md task instructions): this filter classifies a
`Forecast` — it never places an order, never calls into `app.execution`,
and never talks to an exchange. Its output is one more input the Strategy
Engine/Decision Pipeline may choose to consult; nothing here is
authoritative over a trade.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from app.forecasting.schema import Forecast, ForecastStatus


class FilterVerdict(str, Enum):
    PASS = "pass"
    REJECT = "reject"
    NEUTRAL = "neutral"


@dataclass(frozen=True)
class FilterResult:
    verdict: FilterVerdict
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class ForecastFilterConfig:
    min_expected_return_pct: float = 0.0
    max_uncertainty_score: float | None = None
    min_direction_probability: float | None = None
    max_data_staleness_seconds: float = 300.0
    require_model_native_quantiles: bool = False


@dataclass(frozen=True)
class ForecastFilter:
    """Stateless classifier over a single `Forecast`. `evaluate()` never
    raises for a normal forecast — it returns REJECT with reasons instead,
    so callers always get a decidable answer."""

    config: ForecastFilterConfig = field(default_factory=ForecastFilterConfig)

    def evaluate(self, forecast: Forecast, *, now_timestamp: object | None = None) -> FilterResult:
        if forecast.status != ForecastStatus.SUCCESS:
            return FilterResult(
                FilterVerdict.REJECT, (f"forecast status is {forecast.status.value}",)
            )

        reasons: list[str] = []

        if self.config.require_model_native_quantiles and not forecast.model.provides_quantiles:
            reasons.append("model does not provide native quantiles")

        if forecast.expected_return_pct is None:
            reasons.append("no expected_return_pct on forecast")
        elif abs(forecast.expected_return_pct) < self.config.min_expected_return_pct:
            reasons.append(
                f"expected_return_pct {forecast.expected_return_pct:.4f} below "
                f"minimum {self.config.min_expected_return_pct}"
            )

        if (
            self.config.max_uncertainty_score is not None
            and forecast.uncertainty_score is not None
            and forecast.uncertainty_score > self.config.max_uncertainty_score
        ):
            reasons.append(
                f"uncertainty_score {forecast.uncertainty_score:.4f} exceeds "
                f"maximum {self.config.max_uncertainty_score}"
            )

        if now_timestamp is not None and forecast.input_data_timestamp is not None:
            staleness = (now_timestamp - forecast.input_data_timestamp).total_seconds()  # type: ignore[operator]
            if staleness > self.config.max_data_staleness_seconds:
                reasons.append(
                    f"input data is {staleness:.0f}s stale, "
                    f"max {self.config.max_data_staleness_seconds}s"
                )

        if reasons:
            return FilterResult(FilterVerdict.REJECT, tuple(reasons))

        if forecast.direction is None or forecast.direction.value == "flat":
            return FilterResult(FilterVerdict.NEUTRAL, ("forecast direction is flat/unknown",))

        return FilterResult(FilterVerdict.PASS)
