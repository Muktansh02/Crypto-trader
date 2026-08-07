"""Request/response schemas for the Phase 6 in-process API.

SCOPE NOTE: these endpoints operate entirely in-memory on candles supplied
in the request body. There is no market-data ingestion (Phase 3), no
persistence (Phase 1 DB), and no auth (Phase 1) yet — see
docs/strategy-engine.md "Known Limitations". This lets the Strategy Engine
be exercised over HTTP today without pretending those phases are done.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel

from app.domain.signal import MarketRegime, SignalAction
from app.strategies.market_types import Timeframe


class CandleIn(BaseModel):
    open_time: datetime
    close_time: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float


class StrategyParameterOut(BaseModel):
    name: str
    type: str
    default: object
    description: str
    minimum: float | None
    maximum: float | None


class StrategySummaryOut(BaseModel):
    strategy_id: str
    strategy_version: str
    enabled: bool
    required_timeframes: list[str]
    preferred_regimes: list[str]
    min_history_candles: int
    parameters: list[StrategyParameterOut]


class GenerateSignalRequest(BaseModel):
    market: str
    timeframe: Timeframe = Timeframe.H1
    candles: list[CandleIn]
    parameter_overrides: dict[str, object] = {}


class SignalOut(BaseModel):
    timestamp: datetime
    market: str
    strategy_id: str
    strategy_version: str
    action: SignalAction
    strength: float
    confidence: float
    regime: MarketRegime
    reason: str
    stop_loss: float | None
    take_profit: float | None


class RegimeDetectRequest(BaseModel):
    market: str
    timeframe: Timeframe = Timeframe.H1
    candles: list[CandleIn]


class RegimeOut(BaseModel):
    regime: MarketRegime
    reason: str
    adx: float | None
    atr_pct: float | None


class BacktestRequest(BaseModel):
    market: str
    timeframe: Timeframe = Timeframe.H1
    candles: list[CandleIn]
    parameter_overrides: dict[str, object] = {}
    starting_equity: float = 10_000.0
    fee_bps: float = 10.0
    slippage_bps: float = 5.0


class RegimeMetricsOut(BaseModel):
    regime: MarketRegime
    trade_count: int
    win_rate: float
    total_net_pnl: float
    average_return_pct: float


class BacktestMetricsOut(BaseModel):
    trade_count: int
    total_net_pnl: float
    total_return_pct: float
    win_rate: float
    profit_factor: float | None
    max_drawdown_pct: float
    sharpe_ratio: float | None
    sortino_ratio: float | None
    average_trade_pnl: float
    expectancy: float
    average_holding_period_seconds: float
    total_fees: float
    total_slippage: float
    benchmark_buy_and_hold_return_pct: float | None
    benchmark_cash_return_pct: float
    by_regime: list[RegimeMetricsOut]


class BacktestResponse(BaseModel):
    mode: str = "BACKTEST"
    strategy_id: str
    strategy_version: str
    market: str
    timeframe: Timeframe
    trade_count: int
    signal_count: int
    metrics: BacktestMetricsOut
