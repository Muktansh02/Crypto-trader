from __future__ import annotations

import random

from app.forecasting.calibration import apply_scale_factor, fit_interval_scale_factor


def test_fit_returns_none_below_min_observations():
    result = fit_interval_scale_factor(
        lower=[1.0] * 5,
        upper=[2.0] * 5,
        actual=[1.5] * 5,
        target_coverage=0.8,
        min_observations=30,
    )
    assert result is None


def test_fit_widens_interval_when_undercovered():
    random.seed(0)
    n = 200
    centers = [100.0] * n
    # true outcomes scattered wider than the stated (too-narrow) interval
    actual = [100.0 + random.uniform(-5, 5) for _ in range(n)]
    lower = [c - 1.0 for c in centers]
    upper = [c + 1.0 for c in centers]

    result = fit_interval_scale_factor(
        lower=lower, upper=upper, actual=actual, target_coverage=0.8, min_observations=30
    )
    assert result is not None
    assert result.scale_factor > 1.0  # interval had to widen to reach 80% coverage
    assert result.n_observations == n
    assert abs(result.achieved_coverage - 0.8) < 0.1


def test_fit_raises_on_mismatched_lengths():
    import pytest

    with pytest.raises(ValueError, match="same length"):
        fit_interval_scale_factor(
            lower=[1.0, 2.0],
            upper=[2.0, 3.0],
            actual=[1.5],
            target_coverage=0.8,
            min_observations=1,
        )


def test_apply_scale_factor_preserves_center():
    lower, upper = apply_scale_factor(90.0, 110.0, scale_factor=2.0)
    assert (lower + upper) / 2 == 100.0
    assert upper - lower == 40.0  # original width 20 * scale 2


def test_apply_scale_factor_one_is_identity():
    lower, upper = apply_scale_factor(95.0, 105.0, scale_factor=1.0)
    assert lower == 95.0
    assert upper == 105.0
