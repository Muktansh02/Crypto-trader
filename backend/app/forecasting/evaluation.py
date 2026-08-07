"""Forecast accuracy metrics.

Pure functions over aligned `(actual, predicted)` sequences — no model or
I/O dependency, so these are trivially unit-testable and reusable by both
the dashboard's accuracy view and `trading_evaluation.py`'s ablation
harness.

Only metrics that are mathematically appropriate for the data are exposed
(task instructions): MAPE is included but documented as unreliable near
zero (irrelevant for crypto spot prices, which are always positive and far
from zero, but the caveat is still recorded for correctness). sMAPE and
MASE are included as MAPE's better-behaved alternatives.
"""

from __future__ import annotations

from dataclasses import dataclass


def _validate_same_length(actual: list[float], predicted: list[float]) -> None:
    if len(actual) != len(predicted):
        raise ValueError(f"length mismatch: actual={len(actual)}, predicted={len(predicted)}")
    if not actual:
        raise ValueError("actual/predicted must not be empty")


def mae(actual: list[float], predicted: list[float]) -> float:
    _validate_same_length(actual, predicted)
    return sum(abs(a - p) for a, p in zip(actual, predicted, strict=True)) / len(actual)


def rmse(actual: list[float], predicted: list[float]) -> float:
    _validate_same_length(actual, predicted)
    return (sum((a - p) ** 2 for a, p in zip(actual, predicted, strict=True)) / len(actual)) ** 0.5


def mape(actual: list[float], predicted: list[float]) -> float | None:
    """Mean Absolute Percentage Error, as a percentage. Returns `None`
    (rather than raising or dividing by zero) if any actual value is zero —
    MAPE is mathematically undefined there. Not expected to trigger for
    crypto spot prices (always strictly positive), but guarded regardless
    since this function may be reused for other series later."""
    _validate_same_length(actual, predicted)
    if any(a == 0 for a in actual):
        return None
    return (
        sum(abs((a - p) / a) for a, p in zip(actual, predicted, strict=True)) / len(actual)
    ) * 100


def smape(actual: list[float], predicted: list[float]) -> float:
    """Symmetric MAPE — bounded [0, 200], better-behaved than MAPE near
    small values."""
    _validate_same_length(actual, predicted)
    total = 0.0
    for a, p in zip(actual, predicted, strict=True):
        denom = abs(a) + abs(p)
        total += 0.0 if denom == 0 else abs(a - p) / denom
    return (total / len(actual)) * 200


def mase(
    actual: list[float], predicted: list[float], *, in_sample_history: list[float]
) -> float | None:
    """Mean Absolute Scaled Error — MAE of the forecast scaled by the MAE of
    a naive one-step-ahead forecast over `in_sample_history` (Hyndman &
    Koehler). Returns `None` if there isn't enough in-sample history to
    compute the naive-forecast scale (fewer than 2 points)."""
    _validate_same_length(actual, predicted)
    if len(in_sample_history) < 2:
        return None
    naive_errors = [
        abs(in_sample_history[i] - in_sample_history[i - 1])
        for i in range(1, len(in_sample_history))
    ]
    scale = sum(naive_errors) / len(naive_errors)
    if scale == 0:
        return None
    return mae(actual, predicted) / scale


def directional_accuracy(actual_changes: list[float], predicted_changes: list[float]) -> float:
    """Fraction of steps where the predicted direction (sign of change vs.
    the prior actual value) matches the realized direction. `_changes`
    arrays should already be `value[i] - previous_value` for each series."""
    _validate_same_length(actual_changes, predicted_changes)
    correct = sum(
        1
        for a, p in zip(actual_changes, predicted_changes, strict=True)
        if (a > 0 and p > 0) or (a < 0 and p < 0) or (a == 0 and p == 0)
    )
    return correct / len(actual_changes)


@dataclass(frozen=True)
class DirectionalPrecisionRecall:
    """Precision/recall for the "predicted UP" class, treating actual
    direction as ground truth. Meaningful only when both classes (up/down)
    appear in the sample — see `directional_precision_recall`'s docstring."""

    precision_up: float | None
    recall_up: float | None
    predicted_up_count: int
    actual_up_count: int


def directional_precision_recall(
    actual_changes: list[float], predicted_changes: list[float]
) -> DirectionalPrecisionRecall:
    """Precision/recall of the model's UP calls. `None` for a metric when
    its denominator is zero (e.g. the model never predicted UP) — never
    fabricated as 0 or 1, which would misleadingly imply a measured result
    (task instructions: only use metrics meaningful for the data)."""
    _validate_same_length(actual_changes, predicted_changes)
    predicted_up = [p > 0 for p in predicted_changes]
    actual_up = [a > 0 for a in actual_changes]
    true_positives = sum(1 for p, a in zip(predicted_up, actual_up, strict=True) if p and a)
    predicted_up_count = sum(predicted_up)
    actual_up_count = sum(actual_up)
    precision = true_positives / predicted_up_count if predicted_up_count else None
    recall = true_positives / actual_up_count if actual_up_count else None
    return DirectionalPrecisionRecall(
        precision_up=precision,
        recall_up=recall,
        predicted_up_count=predicted_up_count,
        actual_up_count=actual_up_count,
    )


def prediction_interval_coverage(
    actual: list[float], lower: list[float], upper: list[float]
) -> float:
    """Fraction of realized values that actually fell within their
    predicted interval — the standard calibration check for a stated
    quantile range (e.g. a nominal 80% interval should cover ~80% of
    outcomes; systematic over/under-coverage indicates miscalibration, see
    `calibration.py`)."""
    if not (len(actual) == len(lower) == len(upper)):
        raise ValueError("actual/lower/upper must be the same length")
    if not actual:
        raise ValueError("actual must not be empty")
    covered = sum(1 for a, lo, hi in zip(actual, lower, upper, strict=True) if lo <= a <= hi)
    return covered / len(actual)
