from __future__ import annotations

import datetime as dt

from app.research.config import ExperimentConfig, StrategySpec
from app.research.data_quality import DataQualityReport
from app.research.warnings_engine import (
    WarningCategory,
    WarningSeverity,
    check_data_quality,
    check_minimum_sample,
    check_multiple_testing,
    check_survivorship_bias,
)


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
