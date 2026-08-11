"""Train/validation/test generalization check (task spec §"Overfitting
Detection" / "Train / Validation / Test Separation"). Runs the primary
ablation variant once per chronological segment (`splits.chronological_split`)
and reports each segment's metrics side by side so `warnings_engine.py`'s
`check_overfitting_generalization` can compare them — this module never
selects parameters using `test`, and the split boundaries are computed once
up front, never adjusted after seeing a segment's result."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from app.domain.market import Candle
from app.research.config import ExperimentConfig, ExperimentVariant
from app.research.execute import run_variant_backtest
from app.research.metrics_ext import ExtendedMetrics, compute_extended_metrics
from app.research.splits import chronological_split

# Below this many candles in a segment, its metrics are not computed at all
# (matches the "never fabricate a metric for an insufficient sample"
# convention `app.backtesting.metrics` already uses) — reported as `None`.
MIN_CANDLES_PER_SEGMENT = 20


@dataclass
class TrainValTestResult:
    train_metrics: ExtendedMetrics | None
    validation_metrics: ExtendedMetrics | None
    test_metrics: ExtendedMetrics | None


def _segment_metrics(
    config: ExperimentConfig, variant: ExperimentVariant, segment: list[Candle]
) -> ExtendedMetrics | None:
    if len(segment) < MIN_CANDLES_PER_SEGMENT:
        return None
    bt_result = run_variant_backtest(config, variant, segment)
    return compute_extended_metrics(
        equity_curve=bt_result.equity_curve,
        trades=bt_result.trades,
        initial_capital=config.initial_capital,
        total_fees=sum((t.fees for t in bt_result.trades), Decimal(0)),
        total_slippage=sum((t.slippage for t in bt_result.trades), Decimal(0)),
    )


def run_train_validation_test(
    config: ExperimentConfig, variant: ExperimentVariant, candles: list[Candle]
) -> TrainValTestResult:
    spec = config.overfitting_check
    split = chronological_split(
        candles,
        train_frac=spec.train_frac,
        validation_frac=spec.validation_frac,
        test_frac=spec.test_frac,
    )
    return TrainValTestResult(
        train_metrics=_segment_metrics(config, variant, split.train),
        validation_metrics=_segment_metrics(config, variant, split.validation),
        test_metrics=_segment_metrics(config, variant, split.test),
    )
