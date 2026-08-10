"""Parameter sensitivity analysis (task spec §"Parameter Sensitivity" /
§"Parameter Heatmap" / §"Robustness Test"). Sweeps one strategy parameter
across a list of values, running a full backtest at each, and flags
HIGH_OVERFITTING_RISK when profitability exists only at one narrow,
precisely-tuned value — never optimizes automatically (task spec: "The
objective is robustness," not finding the best parameter)."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from app.domain.market import Candle
from app.research.config import ExperimentConfig, ExperimentVariant
from app.research.execute import run_variant_backtest

# If the fraction of *profitable* parameter values in the sweep falls below
# this threshold, or profitability is confined to a single value with its
# immediate neighbors unprofitable, flag high overfitting risk.
_MIN_PROFITABLE_NEIGHBOR_FRACTION = 0.5


@dataclass
class SensitivityPoint:
    parameter_value: float
    total_return_pct: Decimal | None
    sharpe_ratio: Decimal | None
    max_drawdown_pct: Decimal | None
    num_trades: int


@dataclass
class SensitivityResult:
    parameter: str
    points: list[SensitivityPoint] = field(default_factory=list)
    high_overfitting_risk: bool = False
    notes: list[str] = field(default_factory=list)


def run_sensitivity(
    config: ExperimentConfig,
    variant: ExperimentVariant,
    candles: list[Candle],
    *,
    parameter: str | None = None,
    values: list[float] | None = None,
) -> SensitivityResult:
    parameter = parameter or config.sensitivity.parameter
    values = values or config.sensitivity.values
    if not parameter or not values:
        raise ValueError("sensitivity analysis requires a parameter name and at least one value")

    result = SensitivityResult(parameter=parameter)
    for value in values:
        swept_strategy = config.strategy.model_copy(
            update={"parameters": {**config.strategy.parameters, parameter: value}}
        )
        swept_config = config.model_copy(update={"strategy": swept_strategy})
        bt_result = run_variant_backtest(
            swept_config,
            variant,
            candles,
            backtest_id=f"{config.experiment_id}:sens:{parameter}={value}",
        )
        metrics = bt_result.metrics
        result.points.append(
            SensitivityPoint(
                parameter_value=value,
                total_return_pct=metrics.total_return_pct if metrics else None,
                sharpe_ratio=metrics.sharpe_ratio if metrics else None,
                max_drawdown_pct=metrics.max_drawdown_pct if metrics else None,
                num_trades=len(bt_result.trades),
            )
        )

    profitable_flags = [
        (p.total_return_pct is not None and p.total_return_pct > 0) for p in result.points
    ]
    if profitable_flags:
        profitable_fraction = sum(profitable_flags) / len(profitable_flags)
        if profitable_fraction < _MIN_PROFITABLE_NEIGHBOR_FRACTION:
            # Robustness check: is the (rare) profitable point isolated,
            # with unprofitable neighbors on both sides? That's the
            # "collapses with small parameter changes" pattern the task
            # spec calls out explicitly.
            isolated_peaks = 0
            for i, flag in enumerate(profitable_flags):
                if not flag:
                    continue
                left_bad = i == 0 or not profitable_flags[i - 1]
                right_bad = i == len(profitable_flags) - 1 or not profitable_flags[i + 1]
                if left_bad and right_bad:
                    isolated_peaks += 1
            if isolated_peaks > 0:
                result.high_overfitting_risk = True
                result.notes.append(
                    "HIGH OVERFITTING RISK: profitability exists only at isolated parameter "
                    f"value(s) with unprofitable neighbors on both sides "
                    f"({sum(profitable_flags)}/{len(profitable_flags)} values profitable)"
                )
        if profitable_fraction == 0:
            result.notes.append("no parameter value in the sweep was profitable")
    return result
