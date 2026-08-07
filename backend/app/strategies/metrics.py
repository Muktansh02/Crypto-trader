"""Strategy performance metrics — computed identically for Backtest and
Forward-Test results (ARCHITECTURE.md §15 requires the same code path across
modes so results are comparable; this module is written to be reused
unchanged once Forward-Test/Live wiring exists).

All returns/PnL here are NET of the transaction costs already applied by the
backtest runner (fees, slippage) — see `docs/strategy-engine.md`
"Transaction Cost Realism". Nothing here reports gross performance as if it
were real.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime

from app.domain.signal import MarketRegime
from app.strategies.market_types import Candle


@dataclass(frozen=True)
class ClosedTrade:
    market: str
    strategy_id: str
    strategy_version: str
    entry_time: datetime
    exit_time: datetime
    entry_price: float
    exit_price: float
    quantity: float
    fees_paid: float = 0.0
    slippage_cost: float = 0.0
    regime_at_entry: MarketRegime = MarketRegime.UNKNOWN

    @property
    def gross_pnl(self) -> float:
        return (self.exit_price - self.entry_price) * self.quantity

    @property
    def net_pnl(self) -> float:
        return self.gross_pnl - self.fees_paid - self.slippage_cost

    @property
    def cost_basis(self) -> float:
        return self.entry_price * self.quantity

    @property
    def return_pct(self) -> float:
        return (self.net_pnl / self.cost_basis * 100) if self.cost_basis else 0.0

    @property
    def holding_period_seconds(self) -> float:
        return (self.exit_time - self.entry_time).total_seconds()

    @property
    def is_win(self) -> bool:
        return self.net_pnl > 0


@dataclass(frozen=True)
class StrategyMetrics:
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
    benchmark_buy_and_hold_return_pct: float | None = None
    by_regime: dict[MarketRegime, RegimeMetrics] = field(default_factory=dict)


@dataclass(frozen=True)
class RegimeMetrics:
    regime: MarketRegime
    trade_count: int
    win_rate: float
    total_net_pnl: float
    average_return_pct: float


def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def _stdev(xs: list[float]) -> float:
    if len(xs) < 2:
        return 0.0
    m = _mean(xs)
    return float((sum((x - m) ** 2 for x in xs) / (len(xs) - 1)) ** 0.5)


def max_drawdown_pct(equity_curve: list[float]) -> float:
    if not equity_curve:
        return 0.0
    peak = equity_curve[0]
    max_dd = 0.0
    for value in equity_curve:
        peak = max(peak, value)
        if peak > 0:
            dd = (peak - value) / peak * 100
            max_dd = max(max_dd, dd)
    return max_dd


def sharpe_ratio(
    period_returns: list[float], *, periods_per_year: float, risk_free_rate: float = 0.0
) -> float | None:
    if len(period_returns) < 2:
        return None
    excess = [r - risk_free_rate / periods_per_year for r in period_returns]
    std = _stdev(excess)
    if std == 0:
        return None
    return _mean(excess) / std * math.sqrt(periods_per_year)


def sortino_ratio(
    period_returns: list[float], *, periods_per_year: float, risk_free_rate: float = 0.0
) -> float | None:
    if len(period_returns) < 2:
        return None
    target = risk_free_rate / periods_per_year
    downside = [min(0.0, r - target) for r in period_returns]
    downside_dev = float((sum(d**2 for d in downside) / len(downside)) ** 0.5)
    if downside_dev == 0:
        return None
    return float((_mean(period_returns) - target) / downside_dev * math.sqrt(periods_per_year))


def buy_and_hold_return_pct(candles: list[Candle]) -> float | None:
    if len(candles) < 2 or candles[0].close == 0:
        return None
    return (candles[-1].close - candles[0].close) / candles[0].close * 100


def compute_metrics(
    trades: list[ClosedTrade],
    *,
    equity_curve: list[float],
    period_returns: list[float],
    periods_per_year: float,
    starting_equity: float,
    benchmark_candles: list[Candle] | None = None,
    risk_free_rate: float = 0.0,
) -> StrategyMetrics:
    trade_count = len(trades)
    total_net_pnl = sum(t.net_pnl for t in trades)
    wins = [t for t in trades if t.is_win]
    losses = [t for t in trades if not t.is_win]
    gross_profit = sum(t.net_pnl for t in wins)
    gross_loss = abs(sum(t.net_pnl for t in losses))
    win_rate = (len(wins) / trade_count) if trade_count else 0.0
    profit_factor = (
        (gross_profit / gross_loss) if gross_loss > 0 else (None if gross_profit == 0 else math.inf)
    )
    avg_trade_pnl = (total_net_pnl / trade_count) if trade_count else 0.0
    avg_win = _mean([t.net_pnl for t in wins])
    avg_loss = _mean([t.net_pnl for t in losses])
    expectancy = win_rate * avg_win + (1 - win_rate) * avg_loss if trade_count else 0.0
    avg_holding = _mean([t.holding_period_seconds for t in trades])
    total_fees = sum(t.fees_paid for t in trades)
    total_slippage = sum(t.slippage_cost for t in trades)
    total_return_pct = (
        (equity_curve[-1] - starting_equity) / starting_equity * 100
        if equity_curve and starting_equity
        else 0.0
    )

    by_regime: dict[MarketRegime, RegimeMetrics] = {}
    for regime in MarketRegime:
        regime_trades = [t for t in trades if t.regime_at_entry is regime]
        if not regime_trades:
            continue
        r_wins = [t for t in regime_trades if t.is_win]
        by_regime[regime] = RegimeMetrics(
            regime=regime,
            trade_count=len(regime_trades),
            win_rate=len(r_wins) / len(regime_trades),
            total_net_pnl=sum(t.net_pnl for t in regime_trades),
            average_return_pct=_mean([t.return_pct for t in regime_trades]),
        )

    return StrategyMetrics(
        trade_count=trade_count,
        total_net_pnl=total_net_pnl,
        total_return_pct=total_return_pct,
        win_rate=win_rate,
        profit_factor=profit_factor,
        max_drawdown_pct=max_drawdown_pct(equity_curve),
        sharpe_ratio=sharpe_ratio(
            period_returns, periods_per_year=periods_per_year, risk_free_rate=risk_free_rate
        ),
        sortino_ratio=sortino_ratio(
            period_returns, periods_per_year=periods_per_year, risk_free_rate=risk_free_rate
        ),
        average_trade_pnl=avg_trade_pnl,
        expectancy=expectancy,
        average_holding_period_seconds=avg_holding,
        total_fees=total_fees,
        total_slippage=total_slippage,
        benchmark_buy_and_hold_return_pct=(
            buy_and_hold_return_pct(benchmark_candles) if benchmark_candles else None
        ),
        by_regime=by_regime,
    )
