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
from app.research.attribution import ComponentContribution
from app.research.config import ExperimentConfig
from app.research.data_quality import DataQualityReport
from app.research.metrics_ext import ExtendedMetrics
from app.research.overfitting import TrainValTestResult
from app.research.sensitivity import SensitivityResult
from app.research.walk_forward import WalkForwardResult

# Task spec §"Overfitting Detection": "high training performance, poor
# out-of-sample performance." A return this large or more counts as
# "excellent"; a return this small or less (including any loss) counts as
# "poor" — deliberately conservative so the check only fires on the
# textbook overfitting signature, not routine variance between segments.
EXCELLENT_RETURN_PCT_THRESHOLD = Decimal(5)
POOR_RETURN_PCT_THRESHOLD = Decimal(0)

# Task spec §"Low Incremental Value": flag when added cost/complexity (here:
# LLM spend) buys little or negative improvement. A return-pct delta at or
# below this magnitude (either sign) counts as "little improvement" for a
# component that cost real money to add.
LOW_INCREMENTAL_VALUE_RETURN_THRESHOLD_PCT = Decimal("0.5")
LOW_INCREMENTAL_VALUE_MIN_COST_USD = Decimal("0.01")

# Task spec §"Regression": "Flag REGRESSION when performance materially
# deteriorates" — a drop of this many percentage points in total return
# (or worse) against the previously approved version counts as material.
REGRESSION_RETURN_PCT_DROP_THRESHOLD = Decimal(10)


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
    # Phase 12 additions (task spec §"Robustness"/"Low Incremental Value"/
    # "Regression").
    FRAGILE_PARAMETER_REGION = "FRAGILE_PARAMETER_REGION"
    LOW_INCREMENTAL_VALUE = "LOW_INCREMENTAL_VALUE"
    REGRESSION = "REGRESSION"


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
    """Robustness (task spec §"Robustness"): flags `FRAGILE_PARAMETER_REGION`
    when profitability exists only in a narrow parameter window — a
    *robustness* finding, kept distinct from the train/validation/test
    generalization check in `check_overfitting_generalization` below, which
    is what the task spec's own "Overfitting Detection" section actually
    describes."""
    warnings: list[ResearchWarning] = []
    if sensitivity is not None and sensitivity.high_overfitting_risk:
        warnings.extend(
            ResearchWarning(
                WarningCategory.FRAGILE_PARAMETER_REGION, WarningSeverity.CRITICAL, note
            )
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


def check_overfitting_generalization(result: TrainValTestResult | None) -> list[ResearchWarning]:
    """Task spec §"Overfitting Detection" / "OVERFITTING TEST": training =
    excellent, validation = excellent, test = poor -> OVERFITTING. Distinct
    from `check_overfitting` above, which is about parameter-sweep fragility
    (`FRAGILE_PARAMETER_REGION`), not train/validation/test generalization."""
    if result is None:
        return []
    train, validation, test = result.train_metrics, result.validation_metrics, result.test_metrics
    if train is None or validation is None or test is None:
        return []
    tr, va, te = (
        train.core.total_return_pct,
        validation.core.total_return_pct,
        test.core.total_return_pct,
    )
    if tr is None or va is None or te is None:
        return []
    if (
        tr >= EXCELLENT_RETURN_PCT_THRESHOLD
        and va >= EXCELLENT_RETURN_PCT_THRESHOLD
        and te <= POOR_RETURN_PCT_THRESHOLD
    ):
        return [
            ResearchWarning(
                WarningCategory.OVERFITTING,
                WarningSeverity.CRITICAL,
                f"OVERFITTING: train return {tr:.2f}% and validation return {va:.2f}% are both "
                f"strong, but test return {te:.2f}% is poor — the classic overfitting signature "
                "(the strategy fit noise in train/validation that did not generalize to unseen "
                "test data)",
            )
        ]
    return []


def check_low_incremental_value(
    contributions: list[ComponentContribution],
) -> list[ResearchWarning]:
    """Task spec §"Low Incremental Value" / "ABLATION TEST": LLM ON vs OFF
    with roughly equal trading performance but higher LLM cost ->
    LOW_INCREMENTAL_VALUE. Never auto-rejects — surfaced for human review."""
    warnings: list[ResearchWarning] = []
    for contribution in contributions:
        if contribution.component not in ("llm", "forecast_and_llm"):
            continue
        if contribution.return_pct_delta is None or contribution.llm_cost_usd_delta is None:
            continue
        if contribution.llm_cost_usd_delta < LOW_INCREMENTAL_VALUE_MIN_COST_USD:
            continue  # no material spend to weigh against
        if abs(contribution.return_pct_delta) <= LOW_INCREMENTAL_VALUE_RETURN_THRESHOLD_PCT:
            warnings.append(
                ResearchWarning(
                    WarningCategory.LOW_INCREMENTAL_VALUE,
                    WarningSeverity.WARNING,
                    f"LOW INCREMENTAL VALUE: enabling '{contribution.component}' changed return "
                    f"by only {contribution.return_pct_delta:+.2f}pp while costing an estimated "
                    f"${contribution.llm_cost_usd_delta:.4f} in LLM spend for this run — the "
                    "added complexity/cost does not appear to be paying for itself here",
                )
            )
    return warnings


def check_regression(
    *, candidate_return_pct: Decimal | None, previous_return_pct: Decimal | None
) -> list[ResearchWarning]:
    """Task spec §"Regression": compare a candidate against the previous
    approved demo version; flag when performance materially deteriorates.
    Called at candidate-review time (`app/research/candidates.py`), not part
    of `collect_all_warnings` — there is nothing to regress against during a
    plain experiment run."""
    if candidate_return_pct is None or previous_return_pct is None:
        return []
    drop = previous_return_pct - candidate_return_pct
    if drop >= REGRESSION_RETURN_PCT_DROP_THRESHOLD:
        return [
            ResearchWarning(
                WarningCategory.REGRESSION,
                WarningSeverity.CRITICAL,
                f"REGRESSION: candidate return {candidate_return_pct:.2f}% is {drop:.2f}pp worse "
                f"than the previously approved version's {previous_return_pct:.2f}% — performance "
                "has materially deteriorated",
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
    train_val_test: TrainValTestResult | None = None,
    attribution: list[ComponentContribution] | None = None,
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
    warnings += check_overfitting_generalization(train_val_test)
    warnings += check_out_of_sample(walk_forward)
    warnings += check_survivorship_bias(config)
    warnings += check_multiple_testing(experiment_count_this_session)
    if attribution is not None:
        warnings += check_low_incremental_value(attribution)
    if ablation is not None:
        strategy_result = ablation.get(config.variants[-1])
        if strategy_result is not None:
            warnings += check_profit_concentration(strategy_result.metrics)
    return warnings
