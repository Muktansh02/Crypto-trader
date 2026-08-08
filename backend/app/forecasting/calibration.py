"""Optional calibration hook.

Per the task instructions: calibration is optional, must never be trained/
fit on future data, and must never mutate model weights (that would be
fine-tuning, explicitly out of scope). This module only rescales a raw
quantile spread using a single multiplicative factor fit on strictly past
observations — nothing else.

Disabled by default (`CalibrationConfig(enabled=False)`); the forecasting
service must fall back to the model's raw output unchanged when disabled.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CalibrationConfig:
    enabled: bool = False
    interval_scale_factor: float = 1.0


@dataclass(frozen=True)
class CalibrationFitResult:
    """Result of fitting a scale factor against historical (interval,
    outcome) pairs. `n_observations` is recorded so callers can refuse to
    trust a factor fit on too few samples."""

    scale_factor: float
    n_observations: int
    achieved_coverage: float
    target_coverage: float


def fit_interval_scale_factor(
    *,
    lower: list[float],
    upper: list[float],
    actual: list[float],
    target_coverage: float,
    min_observations: int = 30,
) -> CalibrationFitResult | None:
    """Find a multiplicative scale factor for interval half-width that
    brings empirical coverage closer to `target_coverage`, fit on the
    supplied (already chronologically-past, never-future) observations
    only. Returns `None` if fewer than `min_observations` samples are
    given — refuses to fit on an unreliable sample size rather than
    silently producing a noisy factor.

    This is a simple binary-search calibration, not a full conformal-
    prediction implementation — adequate for the coarse "are our stated
    intervals roughly right" check this platform needs; revisit if a more
    rigorous calibration is later required.
    """
    n = len(actual)
    if n < min_observations:
        return None
    if not (len(lower) == len(upper) == n):
        raise ValueError("lower/upper/actual must be the same length")

    centers = [(lo + hi) / 2 for lo, hi in zip(lower, upper, strict=True)]
    half_widths = [(hi - lo) / 2 for lo, hi in zip(lower, upper, strict=True)]

    def coverage_at(scale: float) -> float:
        covered = sum(
            1
            for c, hw, a in zip(centers, half_widths, actual, strict=True)
            if (c - hw * scale) <= a <= (c + hw * scale)
        )
        return covered / n

    lo_scale, hi_scale = 0.1, 10.0
    for _ in range(40):
        mid = (lo_scale + hi_scale) / 2
        if coverage_at(mid) < target_coverage:
            lo_scale = mid
        else:
            hi_scale = mid
    final_scale = (lo_scale + hi_scale) / 2

    return CalibrationFitResult(
        scale_factor=final_scale,
        n_observations=n,
        achieved_coverage=coverage_at(final_scale),
        target_coverage=target_coverage,
    )


def apply_scale_factor(lower: float, upper: float, scale_factor: float) -> tuple[float, float]:
    center = (lower + upper) / 2
    half_width = (upper - lower) / 2 * scale_factor
    return center - half_width, center + half_width
