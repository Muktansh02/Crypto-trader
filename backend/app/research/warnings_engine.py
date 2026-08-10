"""Research warnings (task spec §"Research Warnings"/"Overfitting
Detection"/"Multiple Testing Warning"/"Survivorship Bias"). A pure function
layer — every check here takes already-computed results and returns zero or
more `ResearchWarning`s; nothing here runs a backtest itself. Warnings are
never silently dropped (task spec: "Do not hide unsuccessful experiments")
— `runner.py` persists every one via `ExperimentWarning`."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import Enum

from app.research.ablation import AblationResult
from app.research.config import ExperimentConfig
from app.research.data_quality import DataQualityReport
from app.research.metrics_ext import ExtendedMetrics
from app.research.sensitivity import SensitivityResult
from app.research.walk_forward import WalkForwardResult


class WarningCategory(str, Enum):
    DATA_LEAKAGE = "DATA_LEAKAGE"
    INSUFFICIENT_SAMPLE = "INSUFFICIENT_SAMPLE"
    OVERFITTING = "OVERFITTING"
    SURVIVORSHIP_BIAS = "SURVIVORSHIP_BIAS"
    LOOK_AHEAD_BIAS = "LOOK_AHEAD_BIAS"
    HIGH_PARAMETER_COUNT = "HIGH_PARAMETER_COUNT"
    POOR_OUT_OF_SAMPLE_PERFORMANCE = "POOR_OUT_OF_SAMPLE_PERFORMANCE"
    BACKTEST_FORWARD_DIVERGENCE = "BACKTEST_FORWARD_DIVERGENCE"
    PROFIT_CONCENTRATION = "PROFIT_CONCENTRATION"
    MULTIPLE_TESTING = "MULTIPLE_TESTING"
    PERFORMANCE_DRIFT = "PERFORMANCE_DRIFT"


class WarningSeverity(str, Enum):
    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


@dataclass(frozen=True)
class ResearchWarning:
    category: WarningCategory
    severity: WarningSeverity
    message: str


# Task spec §"Minimum Sample Size" / §"Parameter Sensitivity" defaults.
DEFAULT_MAX_REASONABLE_PARAMETER_COUNT = 8


def check_data_quality(report: DataQualityReport) -> list[ResearchWarning]:
    warnings: list[ResearchWarning] = []
    if not report.is_acceptable:
        warnings.append(
            ResearchWarning(
                WarningCategory.INSUFFICIENT_SAMPLE,
                WarningSeverity.CRITICAL,
                f"data coverage {report.coverage_pct:.2f}% is below the required minimum — "
                "results should not be trusted",
            )
        )
    if report.gaps:
        warnings.append(
            ResearchWarning(
                WarningCategory.DATA_LEAKAGE,
                WarningSeverity.WARNING,
                f"{len(report.gaps)} timestamp gap(s) in the dataset — verify gap handling "
                "policy before trusting equity-curve continuity across them",
            )
        )
    return warnings


def check_minimum_sample(
    config: ExperimentConfig, *, num_trades: int, evaluation_days: float, regimes_observed: int
) -> list[ResearchWarning]:
    warnings: list[ResearchWarning] = []
    ms = config.minimum_sample
    if num_trades < ms.min_trades:
        warnings.append(
            ResearchWarning(
                WarningCategory.INSUFFICIENT_SAMPLE,
                WarningSeverity.CRITICAL,
                f"only {num_trades} trade(s), below the configured minimum of {ms.min_trades} — "
                "status should be INSUFFICIENT_SAMPLE, not a trading conclusion",
            )
        )
    if evaluation_days < ms.min_evaluation_days:
        warnings.append(
            ResearchWarning(
                WarningCategory.INSUFFICIENT_SAMPLE,
                WarningSeverity.WARNING,
                f"only {evaluation_days:.1f} day(s) evaluated, below the configured minimum of "
                f"{ms.min_evaluation_days}",
            )
        )
    if regimes_observed < ms.min_regimes_observed:
        warnings.append(
            ResearchWarning(
                WarningCategory.INSUFFICIENT_SAMPLE,
                WarningSeverity.WARNING,
                f"only {regimes_observed} distinct market regime(s) observed, below the "
                f"configured minimum of {ms.min_regimes_observed} — performance may not "
                "generalize across regimes",
            )
        )
    return warnings


def check_overfitting(
    sensitivity: SensitivityResult | None, *, parameter_count: int
) -> list[ResearchWarning]:
    warnings: list[ResearchWarning] = []
    if sensitivity is not None and sensitivity.high_overfitting_risk:
        warnings.extend(
            ResearchWarning(WarningCategory.OVERFITTING, WarningSeverity.CRITICAL, note)
            for note in sensitivity.notes
        )
    if parameter_count > DEFAULT_MAX_REASONABLE_PARAMETER_COUNT:
        warnings.append(
            ResearchWarning(
                WarningCategory.HIGH_PARAMETER_COUNT,
                WarningSeverity.WARNING,
                f"strategy has {parameter_count} tunable parameters (> "
                f"{DEFAULT_MAX_REASONABLE_PARAMETER_COUNT}) — higher risk of curve-fitting to "
                "this specific historical window",
            )
        )
    return warnings


def check_out_of_sample(walk_forward: WalkForwardResult | None) -> list[ResearchWarning]:
    warnings: list[ResearchWarning] = []
    if walk_forward is None or not walk_forward.windows:
        return warnings
    if not walk_forward.is_consistent:
        warnings.append(
            ResearchWarning(
                WarningCategory.POOR_OUT_OF_SAMPLE_PERFORMANCE,
                WarningSeverity.CRITICAL,
                "fewer than half of walk-forward out-of-sample windows were profitable — "
                "in-sample performance (if any) does not appear to generalize",
            )
        )
    return warnings


def check_profit_concentration(metrics: ExtendedMetrics) -> list[ResearchWarning]:
    warnings: list[ResearchWarning] = []
    if metrics.trade_distribution.is_profit_concentrated:
        top1 = metrics.trade_distribution.profit_concentration_top1_pct
        message = (
            f"total profit is concentrated in a small number of trades "
            f"(top trade = {top1:.1f}% of gross profit)"
            if top1 is not None
            else "total profit is concentrated in a small number of trades — flagged fragile"
        )
        warnings.append(
            ResearchWarning(WarningCategory.PROFIT_CONCENTRATION, WarningSeverity.WARNING, message)
        )
    return warnings


def check_survivorship_bias(config: ExperimentConfig) -> list[ResearchWarning]:
    """This platform has no delisted/inactive-market registry (task spec:
    document this explicitly, don't silently assume it away) — every
    experiment implicitly evaluates only currently-tracked markets, so this
    warning fires unconditionally as a standing disclosure, not a
    computed detection."""
    return [
        ResearchWarning(
            WarningCategory.SURVIVORSHIP_BIAS,
            WarningSeverity.INFO,
            f"experiment evaluates only currently-active market(s) "
            f"{list(config.market_universe)} — this platform has no delisted/inactive-market "
            "tracking, so any historical asset that stopped trading is structurally absent from "
            "every experiment, not just this one",
        )
    ]


def check_multiple_testing(
    experiment_count_this_session: int, *, threshold: int = 5
) -> list[ResearchWarning]:
    if experiment_count_this_session < threshold:
        return []
    return [
        ResearchWarning(
            WarningCategory.MULTIPLE_TESTING,
            WarningSeverity.WARNING,
            f"{experiment_count_this_session} experiments have been run against this dataset/"
            "session — MULTIPLE TESTING / DATA-MINING RISK: a strategy that looks good after "
            "this many trials may simply be the best of many random outcomes, not genuinely "
            "predictive",
        )
    ]


def check_backtest_forward_divergence(
    backtest_metrics: ExtendedMetrics,
    forward_metrics: ExtendedMetrics | None,
    *,
    threshold_pct: Decimal = Decimal(20),
) -> list[ResearchWarning]:
    if forward_metrics is None:
        return []
    bt_ret = backtest_metrics.core.total_return_pct
    fwd_ret = forward_metrics.core.total_return_pct
    if bt_ret is None or fwd_ret is None:
        return []
    if abs(bt_ret - fwd_ret) >= threshold_pct:
        return [
            ResearchWarning(
                WarningCategory.BACKTEST_FORWARD_DIVERGENCE,
                WarningSeverity.CRITICAL,
                f"BACKTEST / FORWARD TEST DIVERGENCE: backtest return {bt_ret:.2f}% vs. "
                f"forward-test-equivalent return {fwd_ret:.2f}% differ by more than "
                f"{threshold_pct}pp",
            )
        ]
    return []


def collect_all_warnings(
    *,
    config: ExperimentConfig,
    data_quality: DataQualityReport,
    ablation: AblationResult | None,
    walk_forward: WalkForwardResult | None,
    sensitivity: SensitivityResult | None,
    num_trades: int,
    evaluation_days: float,
    regimes_observed: int,
    parameter_count: int,
    experiment_count_this_session: int = 1,
) -> list[ResearchWarning]:
    """Aggregates every applicable warning for one experiment run — the
    single call site `runner.py` uses before persisting."""
    warnings: list[ResearchWarning] = []
    warnings += check_data_quality(data_quality)
    warnings += check_minimum_sample(
        config,
        num_trades=num_trades,
        evaluation_days=evaluation_days,
        regimes_observed=regimes_observed,
    )
    warnings += check_overfitting(sensitivity, parameter_count=parameter_count)
    warnings += check_out_of_sample(walk_forward)
    warnings += check_survivorship_bias(config)
    warnings += check_multiple_testing(experiment_count_this_session)
    if ablation is not None:
        strategy_result = ablation.get(config.variants[-1])
        if strategy_result is not None:
            warnings += check_profit_concentration(strategy_result.metrics)
    return warnings
