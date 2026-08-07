from __future__ import annotations

import pytest

from app.strategies.features.normalization import MinMaxNormalizer, ZScoreNormalizer


def test_zscore_transform_requires_fit_first():
    norm = ZScoreNormalizer()
    with pytest.raises(RuntimeError):
        norm.transform(1.0)


def test_zscore_fit_uses_only_given_values():
    train = [1.0, 2.0, 3.0, 4.0, 5.0]
    norm = ZScoreNormalizer().fit(train)
    assert norm.is_fitted
    assert norm.mean == 3.0


def test_zscore_transform_does_not_change_after_fit_refit_not_called():
    """Simulates applying a normalizer fit on a historical/training slice to
    later ("future") values without ever refitting on them — the leakage
    guard described in docs/strategy-engine.md."""
    train = [10.0, 12.0, 14.0]
    norm = ZScoreNormalizer().fit(train)
    mean_before, std_before = norm.mean, norm.std
    future_value = 1000.0  # a wild future outlier
    norm.transform(future_value)
    assert (norm.mean, norm.std) == (mean_before, std_before)


def test_minmax_normalizer_scales_into_unit_range_for_fit_data():
    norm = MinMaxNormalizer().fit([0.0, 5.0, 10.0])
    assert norm.transform(0.0) == 0.0
    assert norm.transform(10.0) == 1.0
    assert norm.transform(5.0) == 0.5


def test_minmax_normalizer_can_exceed_unit_range_for_unseen_future_values():
    """Values outside the fit range are allowed to fall outside [0, 1] — the
    normalizer must not silently clip in a way that hides distribution
    drift, which is itself useful signal."""
    norm = MinMaxNormalizer().fit([0.0, 10.0])
    assert norm.transform(20.0) > 1.0
