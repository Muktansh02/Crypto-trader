"""Backtest runner (task spec §"Backtesting Foundation", §"Reproducibility").

Deliberately thin: it wires `MarketReplayEngine` + `DemoExecutionEngine` +
`compute_performance_metrics` together for an unattended, fast-as-possible
run and packages the result with reproducibility metadata. It does not
implement any concrete strategy — `on_bar` is an injectable hook (a stand-in
for the future Strategy Engine, repo ROADMAP.md Phase 4) that may submit
orders into the replay state each bar; passing `None` runs a "no strategy"
backtest useful only for validating the execution/portfolio machinery
itself (see tests).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal

from app.backtesting.metrics import PerformanceMetrics, compute_performance_metrics
from app.backtesting.replay import MarketReplayEngine, OnBarHook, ReplayState
from app.domain.market import Candle, CandleInterval
from app.domain.trading import TradeJournalEntry, new_id, utcnow
from app.events.bus import EventBus
from app.events.events import BacktestCompletedEvent
from app.execution.demo_engine import DemoExecutionEngine, RiskLimits
from app.execution.fees import FeeModel, FeeSchedule
from app.execution.slippage import FixedPercentageSlippageModel, SlippageModel
from app.portfolio.ledger import VirtualLedger
from app.risk.interface import BasicDemoRiskGate, RiskGate

SOFTWARE_VERSION = "0.5.0"
FEE_MODEL_VERSION = "v1-configurable-bps-placeholder"
SLIPPAGE_MODEL_VERSION = "v1"
EXECUTION_MODEL_VERSION = "v1-orderbook-or-synthetic-candle-liquidity"


@dataclass(frozen=True)
class ReproducibilityMetadata:
    dataset_id: str
    dataset_version: str
    strategy_version: str
    config_version: str
    fee_model_version: str
    slippage_model_version: str
    execution_model_version: str
    software_version: str
    generated_at: dt.datetime = field(default_factory=utcnow)


@dataclass
class BacktestConfig:
    symbol: str
    interval: CandleInterval
    start: dt.datetime
    end: dt.datetime
    initial_capital: Decimal
    backtest_id: str = field(default_factory=new_id)
    exchange: str = "coindcx"
    base_currency: str = "USDT"
    fee_schedule: FeeSchedule | None = None
    slippage_model: SlippageModel | None = None
    limits: RiskLimits | None = None
    synthetic_spread_pct: Decimal = Decimal("0.0005")
    dataset_version: str = "candles-v1"
    strategy_version: str = "none"
    config_version: str = "v1"


@dataclass
class BacktestResult:
    backtest_id: str
    config: BacktestConfig
    status: str  # "completed" | "no_data"
    final_capital: Decimal | None
    equity_curve: list[tuple[dt.datetime, Decimal]]
    trades: list[TradeJournalEntry]
    metrics: PerformanceMetrics | None
    reproducibility: ReproducibilityMetadata
    warnings: list[str] = field(default_factory=list)


class BacktestRunner:
    def __init__(self, *, risk_gate: RiskGate | None = None, event_bus: EventBus | None = None):
        self.risk_gate = risk_gate or BasicDemoRiskGate()
        self.event_bus = event_bus

    def run(
        self,
        *,
        config: BacktestConfig,
        candles: list[Candle],
        on_bar: OnBarHook | None = None,
        account_id: str | None = None,
    ) -> BacktestResult:
        account_id = account_id or f"backtest:{config.backtest_id}"
        reproducibility = ReproducibilityMetadata(
            dataset_id=f"{config.exchange}:{config.symbol}:{config.interval.value}",
            dataset_version=config.dataset_version,
            strategy_version=config.strategy_version,
            config_version=config.config_version,
            fee_model_version=FEE_MODEL_VERSION,
            slippage_model_version=SLIPPAGE_MODEL_VERSION,
            execution_model_version=EXECUTION_MODEL_VERSION,
            software_version=SOFTWARE_VERSION,
        )

        if not candles:
            return BacktestResult(
                backtest_id=config.backtest_id,
                config=config,
                status="no_data",
                final_capital=None,
                equity_curve=[],
                trades=[],
                metrics=None,
                reproducibility=reproducibility,
                warnings=["no candle data available for the requested symbol/interval/date range"],
            )

        engine = DemoExecutionEngine(
            fee_model=FeeModel(config.fee_schedule or FeeSchedule()),
            slippage_model=config.slippage_model or FixedPercentageSlippageModel(),
            risk_gate=self.risk_gate,
            event_bus=self.event_bus,
        )
        ledger = VirtualLedger.new_account(account_id, config.base_currency, config.initial_capital)
        replay_engine = MarketReplayEngine(
            symbol=config.symbol,
            interval=config.interval,
            candles=candles,
            engine=engine,
            limits=config.limits or RiskLimits(),
            exchange=config.exchange,
            synthetic_spread_pct=config.synthetic_spread_pct,
        )
        state = ReplayState(account_id=account_id, symbol=config.symbol, ledger=ledger)
        replay_engine.run_to_completion(state, on_bar=on_bar)

        final_capital = state.equity_curve[-1][1] if state.equity_curve else config.initial_capital
        metrics = compute_performance_metrics(
            equity_curve=state.equity_curve,
            trades=state.journal,
            initial_capital=config.initial_capital,
        )

        result = BacktestResult(
            backtest_id=config.backtest_id,
            config=config,
            status="completed",
            final_capital=final_capital,
            equity_curve=state.equity_curve,
            trades=state.journal,
            metrics=metrics,
            reproducibility=reproducibility,
            warnings=list(metrics.warnings),
        )

        if self.event_bus is not None:
            self.event_bus.publish(
                BacktestCompletedEvent(
                    backtest_id=config.backtest_id, status="completed", final_capital=final_capital
                )
            )
        return result
