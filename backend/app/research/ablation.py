"""Ablation study runner (task spec §"Ablation Studies"). Runs every
variant an `ExperimentConfig` enables (A through F, or a subset) over the
*same* candle series and reports each one's metrics side by side — the
question this answers is "does the forecasting model add value? does the
LLM add value? does the combination add value? does the risk engine improve
risk-adjusted returns?" without assuming the answer is yes (task spec
§"Why This Matters")."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from app.domain.market import Candle
from app.domain.trading import TradeJournalEntry
from app.research.config import ExperimentConfig, ExperimentVariant
from app.research.execute import run_variant_backtest
from app.research.metrics_ext import ExtendedMetrics, compute_extended_metrics


@dataclass
class VariantResult:
    variant: ExperimentVariant
    metrics: ExtendedMetrics
    final_capital: Decimal | None
    num_trades: int
    trades: list[TradeJournalEntry] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    # Task spec §"Cost Analysis": total estimated LLM spend for this
    # variant's run — 0.0 for variants that never consult the LLM (A/B/C).
    llm_cost_usd: float = 0.0


@dataclass
class AblationResult:
    experiment_id: str
    results: dict[ExperimentVariant, VariantResult] = field(default_factory=dict)

    def get(self, variant: ExperimentVariant) -> VariantResult | None:
        return self.results.get(variant)


def run_ablation(config: ExperimentConfig, candles: list[Candle]) -> AblationResult:
    result = AblationResult(experiment_id=config.experiment_id)
    for variant in config.variants:
        llm_cost_accumulator: list[float] = []
        bt_result = run_variant_backtest(
            config, variant, candles, llm_cost_accumulator=llm_cost_accumulator
        )
        ext_metrics = compute_extended_metrics(
            equity_curve=bt_result.equity_curve,
            trades=bt_result.trades,
            initial_capital=config.initial_capital,
            total_fees=sum((t.fees for t in bt_result.trades), Decimal(0)),
            total_slippage=sum((t.slippage for t in bt_result.trades), Decimal(0)),
        )
        result.results[variant] = VariantResult(
            variant=variant,
            metrics=ext_metrics,
            final_capital=bt_result.final_capital,
            num_trades=len(bt_result.trades),
            trades=list(bt_result.trades),
            warnings=list(bt_result.warnings),
            llm_cost_usd=sum(llm_cost_accumulator),
        )
    return result
