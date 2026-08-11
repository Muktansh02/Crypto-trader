from __future__ import annotations

import datetime as dt
from decimal import Decimal

from app.backtesting.metrics import PerformanceMetrics
from app.research.attribution import ComponentContribution
from app.research.config import ExperimentConfig, ExperimentVariant, StrategySpec
from app.research.data_quality import DataQualityReport
from app.research.metrics_ext import ExtendedMetrics
from app.research.overfitting import TrainValTestResult
from app.research.sensitivity import SensitivityResult
from app.research.warnings_engine import (
    WarningCategory,
    WarningSeverity,
    check_data_quality,
    check_low_incremental_value,
    check_minimum_sample,
    check_multiple_testing,
    check_overfitting,
    check_overfitting_generalization,
    check_regression,
    check_survivorship_bias,
)


def _metrics(total_return_pct) -> ExtendedMetrics:
    return ExtendedMetrics(core=PerformanceMetrics(total_return_pct=total_return_pct))


def make_config(**overrides) -> ExperimentConfig:
    defaults = dict(
        experiment_id="exp-1",
        name="test",
        market_universe=("BTC-USDT",),
        timeframe="1h",
        start=dt.datetime(2025, 1, 1, tzinfo=dt.UTC),
        end=dt.datetime(2025, 2, 1, tzinfo=dt.UTC),
        strategy=StrategySpec(strategy_id="baseline-no-trade"),
    )
    defaults.update(overrides)
    return ExperimentConfig(**defaults)


def make_report(**overrides) -> DataQualityReport:
    defaults = dict(
        exchange="coindcx",
        symbol="BTC-USDT",
        interval="1h",
        requested_start=dt.datetime(2025, 1, 1, tzinfo=dt.UTC),
        requested_end=dt.datetime(2025, 2, 1, tzinfo=dt.UTC),
        candle_count=100,
        expected_candle_count=100,
        coverage_pct=100,
        duplicate_count=0,
        is_acceptable=True,
    )
    defaults.update(overrides)
    return DataQualityReport(**defaults)


class TestMinimumSampleWarning:
    def test_below_minimum_trades_flags_critical(self):
        config = make_config()
        warnings = check_minimum_sample(
            config, num_trades=1, evaluation_days=60, regimes_observed=1
        )
        assert any(
            w.category is WarningCategory.INSUFFICIENT_SAMPLE
            and w.severity is WarningSeverity.CRITICAL
            for w in warnings
        )

    def test_sufficient_sample_produces_no_warning(self):
        config = make_config()
        warnings = check_minimum_sample(
            config, num_trades=100, evaluation_days=60, regimes_observed=3
        )
        assert warnings == []


class TestDataQualityWarning:
    def test_unacceptable_coverage_is_critical(self):
        report = make_report(is_acceptable=False, coverage_pct=40)
        warnings = check_data_quality(report)
        assert any(w.severity is WarningSeverity.CRITICAL for w in warnings)

    def test_good_coverage_no_warning(self):
        report = make_report()
        warnings = check_data_quality(report)
        assert warnings == []


class TestSurvivorshipBias:
    def test_always_discloses_no_delisted_market_tracking(self):
        config = make_config()
        warnings = check_survivorship_bias(config)
        assert len(warnings) == 1
        assert warnings[0].category is WarningCategory.SURVIVORSHIP_BIAS


class TestMultipleTesting:
    def test_below_threshold_no_warning(self):
        assert check_multiple_testing(2, threshold=5) == []

    def test_at_or_above_threshold_warns(self):
        warnings = check_multiple_testing(5, threshold=5)
        assert len(warnings) == 1
        assert warnings[0].category is WarningCategory.MULTIPLE_TESTING


class TestOverfittingGeneralization:
    """Task spec §"Overfitting Detection" / "OVERFITTING TEST": synthetic
    train = excellent, validation = excellent, test = poor -> OVERFITTING."""

    def test_excellent_train_validation_poor_test_flags_overfitting(self):
        result = TrainValTestResult(
            train_metrics=_metrics(Decimal(20)),
            validation_metrics=_metrics(Decimal(18)),
            test_metrics=_metrics(Decimal(-5)),
        )
        warnings = check_overfitting_generalization(result)
        assert len(warnings) == 1
        assert warnings[0].category is WarningCategory.OVERFITTING
        assert warnings[0].severity is WarningSeverity.CRITICAL

    def test_consistent_performance_across_segments_does_not_flag(self):
        result = TrainValTestResult(
            train_metrics=_metrics(Decimal(8)),
            validation_metrics=_metrics(Decimal(7)),
            test_metrics=_metrics(Decimal(6)),
        )
        assert check_overfitting_generalization(result) == []

    def test_none_result_returns_no_warnings(self):
        assert check_overfitting_generalization(None) == []

    def test_missing_segment_metrics_returns_no_warnings(self):
        result = TrainValTestResult(
            train_metrics=_metrics(Decimal(20)), validation_metrics=None, test_metrics=None
        )
        assert check_overfitting_generalization(result) == []


class TestFragileParameterRegion:
    """Robustness (task spec §"Robustness"): a sensitivity sweep with an
    isolated profitable peak is FRAGILE_PARAMETER_REGION, not OVERFITTING —
    the two concepts are kept distinct (train/val/test generalization vs.
    parameter-sweep fragility)."""

    def test_isolated_peak_flags_fragile_parameter_region(self):
        sensitivity = SensitivityResult(
            parameter="rsi_period",
            high_overfitting_risk=True,
            notes=["HIGH OVERFITTING RISK: isolated peak"],
        )
        warnings = check_overfitting(sensitivity, parameter_count=2)
        assert any(w.category is WarningCategory.FRAGILE_PARAMETER_REGION for w in warnings)
        assert not any(w.category is WarningCategory.OVERFITTING for w in warnings)


class TestLowIncrementalValue:
    """Task spec §"Low Incremental Value" / "ABLATION TEST": LLM ON vs OFF
    with roughly equal trading performance but higher LLM cost ->
    LOW_INCREMENTAL_VALUE."""

    def test_negligible_return_delta_with_material_cost_flags_low_value(self):
        contributions = [
            ComponentContribution(
                component="llm",
                from_variant=ExperimentVariant.B_STRATEGY,
                to_variant=ExperimentVariant.D_STRATEGY_LLM,
                return_pct_delta=0.1,
                sharpe_delta=0.0,
                max_drawdown_pct_delta=0.0,
                trade_count_delta=0,
                llm_cost_usd_delta=0.42,
            )
        ]
        warnings = check_low_incremental_value(contributions)
        assert len(warnings) == 1
        assert warnings[0].category is WarningCategory.LOW_INCREMENTAL_VALUE

    def test_material_return_improvement_does_not_flag(self):
        contributions = [
            ComponentContribution(
                component="llm",
                from_variant=ExperimentVariant.B_STRATEGY,
                to_variant=ExperimentVariant.D_STRATEGY_LLM,
                return_pct_delta=5.0,
                sharpe_delta=0.5,
                max_drawdown_pct_delta=-1.0,
                trade_count_delta=2,
                llm_cost_usd_delta=0.42,
            )
        ]
        assert check_low_incremental_value(contributions) == []

    def test_no_cost_incurred_does_not_flag(self):
        contributions = [
            ComponentContribution(
                component="llm",
                from_variant=ExperimentVariant.B_STRATEGY,
                to_variant=ExperimentVariant.D_STRATEGY_LLM,
                return_pct_delta=0.05,
                sharpe_delta=0.0,
                max_drawdown_pct_delta=0.0,
                trade_count_delta=0,
                llm_cost_usd_delta=0.0,
            )
        ]
        assert check_low_incremental_value(contributions) == []

    def test_non_llm_component_ignored(self):
        contributions = [
            ComponentContribution(
                component="strategy",
                from_variant=ExperimentVariant.A_BASELINE,
                to_variant=ExperimentVariant.B_STRATEGY,
                return_pct_delta=0.1,
                sharpe_delta=0.0,
                max_drawdown_pct_delta=0.0,
                trade_count_delta=0,
                llm_cost_usd_delta=None,
            )
        ]
        assert check_low_incremental_value(contributions) == []


class TestRegression:
    """Task spec §"Regression": compare a candidate against the previous
    approved demo version; flag when performance materially deteriorates."""

    def test_material_drop_flags_regression(self):
        warnings = check_regression(
            candidate_return_pct=Decimal(2), previous_return_pct=Decimal(20)
        )
        assert len(warnings) == 1
        assert warnings[0].category is WarningCategory.REGRESSION
        assert warnings[0].severity is WarningSeverity.CRITICAL

    def test_small_drop_does_not_flag(self):
        warnings = check_regression(
            candidate_return_pct=Decimal(18), previous_return_pct=Decimal(20)
        )
        assert warnings == []

    def test_improvement_does_not_flag(self):
        warnings = check_regression(
            candidate_return_pct=Decimal(25), previous_return_pct=Decimal(20)
        )
        assert warnings == []

    def test_missing_data_does_not_flag(self):
        assert check_regression(candidate_return_pct=None, previous_return_pct=Decimal(20)) == []
        assert check_regression(candidate_return_pct=Decimal(20), previous_return_pct=None) == []
