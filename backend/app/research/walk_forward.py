"""Walk-forward evaluation (task spec §"Walk-Forward Testing"). Slides a
train/test window across the candle series (expanding or rolling, per
`ExperimentConfig.walk_forward`) and runs the *test* segment of each window
through the backtest pipeline — the train segment exists for future
parameter-selection use (`sensitivity.py` can be pointed at a window's
`train` candles) but this module itself never trades on it. Purpose (task
spec): determine whether performance survives changing market regimes,
rather than trusting one single in-sample/out-of-sample split."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from app.domain.market import Candle
from app.research.config import ExperimentConfig, ExperimentVariant
from app.research.execute import run_variant_backtest
from app.research.metrics_ext import ExtendedMetrics, compute_extended_metrics
from app.research.splits import WalkForwardWindow, generate_walk_forward_windows


@dataclass
class WalkForwardWindowResult:
    window: WalkForwardWindow
    variant: ExperimentVariant
    metrics: ExtendedMetrics
    final_capital: Decimal | None
    num_trades: int
    warnings: list[str] = field(default_factory=list)


@dataclass
class WalkForwardResult:
    variant: ExperimentVariant
    windows: list[WalkForwardWindowResult] = field(default_factory=list)

    @property
    def out_of_sample_returns_pct(self) -> list[Decimal]:
        return [
            w.metrics.core.total_return_pct
            for w in self.windows
            if w.metrics.core.total_return_pct is not None
        ]

    @property
    def is_consistent(self) -> bool:
        """A crude "survives regime change" signal: majority of windows
        profitable out-of-sample. Not a statistical test — see
        `warnings_engine.py` for the formal overfitting/robustness checks
        this feeds into."""
        returns = self.out_of_sample_returns_pct
        if not returns:
            return False
        profitable = sum(1 for r in returns if r > 0)
        return profitable / len(returns) >= 0.5


def run_walk_forward(
    config: ExperimentConfig, variant: ExperimentVariant, candles: list[Candle]
) -> WalkForwardResult:
    wf = config.walk_forward
    windows = generate_walk_forward_windows(
        candles,
        window_type=wf.window_type,
        train_period_days=wf.train_period_days,
        test_period_days=wf.test_period_days,
        step_days=wf.step_days,
    )
    result = WalkForwardResult(variant=variant)
    for window in windows:
        bt_result = run_variant_backtest(
            config,
            variant,
            window.test,
            backtest_id=f"{config.experiment_id}:{variant.value}:wf{window.index}",
        )
        ext_metrics = compute_extended_metrics(
            equity_curve=bt_result.equity_curve,
            trades=bt_result.trades,
            initial_capital=config.initial_capital,
            total_fees=sum((t.fees for t in bt_result.trades), Decimal(0)),
            total_slippage=sum((t.slippage for t in bt_result.trades), Decimal(0)),
        )
        result.windows.append(
            WalkForwardWindowResult(
                window=window,
                variant=variant,
                metrics=ext_metrics,
                final_capital=bt_result.final_capital,
                num_trades=len(bt_result.trades),
                warnings=list(bt_result.warnings),
            )
        )
    return result
