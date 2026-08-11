"""One shared entry point for "run this variant's strategy over these
candles" — every research module (`walk_forward.py`, `ablation.py`,
`sensitivity.py`, `monte_carlo.py`) calls this rather than each wiring
`BacktestRunner`/`pipeline.py` itself."""

from __future__ import annotations

from decimal import Decimal

from app.backtesting.runner import BacktestConfig, BacktestResult, BacktestRunner
from app.domain.market import Candle
from app.execution.demo_engine import RiskLimits
from app.execution.fees import FeeRate, FeeSchedule
from app.execution.slippage import FixedPercentageSlippageModel
from app.research.config import ExperimentConfig, ExperimentVariant
from app.research.pipeline import build_on_bar, build_pipeline_components


def run_variant_backtest(
    config: ExperimentConfig,
    variant: ExperimentVariant,
    candles: list[Candle],
    *,
    initial_capital: Decimal | None = None,
    backtest_id: str | None = None,
    llm_cost_accumulator: list[float] | None = None,
) -> BacktestResult:
    """Runs exactly one (experiment config, ablation variant, candle set)
    combination through `BacktestRunner` — the same execution engine Demo
    Trading and ordinary backtests use (fees/slippage/spread/liquidity, no
    separate "research mode" simulator). Pass `llm_cost_accumulator` (task
    spec §"Cost Analysis") to collect this run's per-bar estimated LLM spend
    without changing this function's return type for the other three
    callers that don't need it."""
    components = build_pipeline_components(
        config, variant=variant, llm_cost_accumulator=llm_cost_accumulator
    )
    on_bar = build_on_bar(components)

    fee_schedule = FeeSchedule(
        default=FeeRate(maker_bps=config.fees.maker_bps, taker_bps=config.fees.taker_bps)
    )
    slippage_model = FixedPercentageSlippageModel(slippage_pct=config.slippage.slippage_pct)

    bt_config = BacktestConfig(
        symbol=config.market_universe[0],
        interval=config.timeframe,
        start=config.start,
        end=config.end,
        initial_capital=initial_capital if initial_capital is not None else config.initial_capital,
        backtest_id=backtest_id or f"{config.experiment_id}:{variant.value}",
        exchange=config.exchange,
        base_currency=config.base_currency,
        fee_schedule=fee_schedule,
        slippage_model=slippage_model,
        limits=RiskLimits(
            max_position_size_pct=config.risk.max_position_size_pct,
            max_open_positions=config.risk.max_open_positions,
            max_capital_deployed_pct=config.risk.max_capital_deployed_pct,
        ),
        dataset_version="candles-v1",
        strategy_version=f"{config.strategy.strategy_id}:{variant.value}",
        config_version=str(config.random_seed),
    )

    runner = (
        BacktestRunner()
    )  # defaults risk_gate to BasicDemoRiskGate() — see pipeline.py docstring
    return runner.run(config=bt_config, candles=candles, on_bar=on_bar)
