"""CRITICAL TEST (task spec, verbatim): Experiment A has a good historical
result; Experiment B has a *better* historical result but a poor
out-of-sample result. Expected: B is flagged for poor generalization, A is
not — proving the warnings engine judges generalization, not raw backtest
return."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

from app.backtesting.metrics import PerformanceMetrics
from app.research.config import ExperimentVariant
from app.research.metrics_ext import ExtendedMetrics
from app.research.splits import WalkForwardWindow
from app.research.walk_forward import WalkForwardResult, WalkForwardWindowResult
from app.research.warnings_engine import WarningCategory, check_out_of_sample


def _window_result(variant, return_pct: Decimal) -> WalkForwardWindowResult:
    window = WalkForwardWindow(
        index=0,
        train=[],
        test=[],
        train_start=dt.datetime(2025, 1, 1, tzinfo=dt.UTC),
        train_end=dt.datetime(2025, 2, 1, tzinfo=dt.UTC),
        test_start=dt.datetime(2025, 2, 1, tzinfo=dt.UTC),
        test_end=dt.datetime(2025, 3, 1, tzinfo=dt.UTC),
    )
    return WalkForwardWindowResult(
        window=window,
        variant=variant,
        metrics=ExtendedMetrics(core=PerformanceMetrics(total_return_pct=return_pct)),
        final_capital=None,
        num_trades=5,
    )


class TestCriticalGeneralization:
    def test_better_backtest_but_poor_out_of_sample_is_flagged(self):
        # Experiment A: good historical result (backtest return 8%), and it
        # *survives* out-of-sample (majority of walk-forward windows
        # profitable).
        experiment_a_backtest_return = Decimal(8)
        experiment_a_walk_forward = WalkForwardResult(
            variant=ExperimentVariant.B_STRATEGY,
            windows=[
                _window_result(ExperimentVariant.B_STRATEGY, Decimal(3)),
                _window_result(ExperimentVariant.B_STRATEGY, Decimal(2)),
                _window_result(ExperimentVariant.B_STRATEGY, Decimal(1)),
            ],
        )

        # Experiment B: BETTER historical result (backtest return 25%, more
        # than A's), but it does NOT survive out-of-sample — most
        # walk-forward windows are losers.
        experiment_b_backtest_return = Decimal(25)
        experiment_b_walk_forward = WalkForwardResult(
            variant=ExperimentVariant.B_STRATEGY,
            windows=[
                _window_result(ExperimentVariant.B_STRATEGY, Decimal(-4)),
                _window_result(ExperimentVariant.B_STRATEGY, Decimal(-3)),
                _window_result(ExperimentVariant.B_STRATEGY, Decimal(1)),
            ],
        )

        assert experiment_b_backtest_return > experiment_a_backtest_return

        warnings_a = check_out_of_sample(experiment_a_walk_forward)
        warnings_b = check_out_of_sample(experiment_b_walk_forward)

        assert warnings_a == []
        assert any(w.category is WarningCategory.POOR_OUT_OF_SAMPLE_PERFORMANCE for w in warnings_b)
