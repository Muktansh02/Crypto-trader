from __future__ import annotations

import pytest

from app.forecasting.evaluation import (
    directional_accuracy,
    directional_precision_recall,
    mae,
    mape,
    mase,
    prediction_interval_coverage,
    rmse,
    smape,
)


def test_mae_and_rmse_basic():
    actual = [1.0, 2.0, 3.0]
    predicted = [1.0, 2.0, 5.0]
    assert mae(actual, predicted) == pytest.approx((0 + 0 + 2) / 3)
    assert rmse(actual, predicted) == pytest.approx((4 / 3) ** 0.5)


def test_mae_length_mismatch_raises():
    with pytest.raises(ValueError, match="length mismatch"):
        mae([1.0], [1.0, 2.0])


def test_mae_empty_raises():
    with pytest.raises(ValueError, match="must not be empty"):
        mae([], [])


def test_mape_returns_none_for_zero_actual():
    assert mape([0.0, 1.0], [1.0, 1.0]) is None


def test_mape_basic():
    result = mape([100.0], [110.0])
    assert result == pytest.approx(10.0)


def test_smape_bounded_and_symmetric():
    value = smape([100.0], [90.0])
    assert 0 <= value <= 200
    # symmetric: swapping actual/predicted gives the same result
    assert smape([90.0], [100.0]) == pytest.approx(value)


def test_mase_returns_none_with_insufficient_history():
    assert mase([1.0], [1.0], in_sample_history=[1.0]) is None


def test_mase_returns_none_when_naive_scale_is_zero():
    assert mase([1.0], [2.0], in_sample_history=[5.0, 5.0, 5.0]) is None


def test_mase_scales_by_naive_forecast_error():
    # naive one-step errors: |6-5|=1, |7-6|=1 -> scale=1
    result = mase([10.0], [12.0], in_sample_history=[5.0, 6.0, 7.0])
    assert result == pytest.approx(2.0)


def test_directional_accuracy_all_correct():
    assert directional_accuracy([1.0, -1.0, 0.0], [2.0, -0.5, 0.0]) == 1.0


def test_directional_accuracy_half_correct():
    assert directional_accuracy([1.0, -1.0], [1.0, 1.0]) == 0.5


def test_directional_precision_recall_none_when_no_up_predictions():
    result = directional_precision_recall([1.0, -1.0], [-1.0, -1.0])
    assert result.precision_up is None
    assert result.predicted_up_count == 0


def test_directional_precision_recall_computes_correctly():
    # predicted up: [True, True, False]; actual up: [True, False, False]
    result = directional_precision_recall([1.0, -1.0, -1.0], [1.0, 1.0, -1.0])
    assert result.predicted_up_count == 2
    assert result.actual_up_count == 1
    assert result.precision_up == pytest.approx(0.5)
    assert result.recall_up == pytest.approx(1.0)


def test_prediction_interval_coverage():
    actual = [1.0, 5.0, 3.0]
    lower = [0.0, 0.0, 0.0]
    upper = [2.0, 2.0, 4.0]
    # covered: 1.0 in [0,2] yes; 5.0 in [0,2] no; 3.0 in [0,4] yes
    assert prediction_interval_coverage(actual, lower, upper) == pytest.approx(2 / 3)


def test_prediction_interval_coverage_length_mismatch():
    with pytest.raises(ValueError, match="same length"):
        prediction_interval_coverage([1.0], [1.0, 2.0], [1.0, 2.0])
