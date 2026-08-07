"""Performance analytics (task spec §"Performance Metrics").

Every metric that needs a minimum sample size is `None` (not a fabricated
0 or an exception) when that minimum isn't met, with a human-readable note
appended to `PerformanceMetrics.warnings` explaining why — "Do not fabricate
metrics when insufficient data exists. Clearly label metrics as unavailable
when sample size is insufficient."

Shared by Demo Trading (an account's rolling equity curve/trade journal) and
Backtesting (a completed run's equity curve/trade journal) — same code path,
so results are directly comparable (ARCHITECTURE.md §15).
"""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass, field
from decimal import Decimal

from app.domain.trading import TradeJournalEntry

MIN_TRADES_FOR_WIN_RATE = 1
MIN_TRADES_FOR_PROFIT_FACTOR = 1  # needs >=1 win AND >=1 loss, checked explicitly
MIN_RETURNS_FOR_RATIOS = 2


@dataclass
class PerformanceMetrics:
    total_return: Decimal | None = None
    total_return_pct: Decimal | None = None
    cumulative_pnl: Decimal | None = None
    num_trades: int = 0
    win_rate: Decimal | None = None
    loss_rate: Decimal | None = None
    average_winning_trade: Decimal | None = None
    average_losing_trade: Decimal | None = None
    profit_factor: Decimal | None = None
    expectancy: Decimal | None = None
    max_drawdown_pct: Decimal | None = None
    average_drawdown_pct: Decimal | None = None
    recovery_factor: Decimal | None = None
    average_trade_duration_seconds: float | None = None
    volatility_pct: Decimal | None = None
    sharpe_ratio: Decimal | None = None
    sortino_ratio: Decimal | None = None
    calmar_ratio: Decimal | None = None
    warnings: list[str] = field(default_factory=list)


def _drawdown_series(equity_curve: list[tuple[dt.datetime, Decimal]]) -> list[Decimal]:
    """Percentage drawdown from the running peak at each point."""
    drawdowns: list[Decimal] = []
    peak: Decimal | None = None
    for _, value in equity_curve:
        peak = value if peak is None else max(peak, value)
        if peak > 0:
            drawdowns.append(((peak - value) / peak) * Decimal(100))
        else:
            drawdowns.append(Decimal(0))
    return drawdowns


def _period_returns(equity_curve: list[tuple[dt.datetime, Decimal]]) -> list[Decimal]:
    returns: list[Decimal] = []
    for i in range(1, len(equity_curve)):
        prev = equity_curve[i - 1][1]
        curr = equity_curve[i][1]
        if prev > 0:
            returns.append((curr - prev) / prev)
    return returns


def _mean(values: list[Decimal]) -> Decimal:
    return sum(values, Decimal(0)) / Decimal(len(values))


def _stdev(values: list[Decimal]) -> Decimal:
    if len(values) < 2:
        return Decimal(0)
    m = _mean(values)
    variance = sum(((v - m) ** 2 for v in values), Decimal(0)) / Decimal(len(values) - 1)
    return Decimal(math.sqrt(float(variance))) if variance > 0 else Decimal(0)


def compute_performance_metrics(
    *,
    equity_curve: list[tuple[dt.datetime, Decimal]],
    trades: list[TradeJournalEntry],
    initial_capital: Decimal,
    periods_per_year: int = 365,
    risk_free_rate_pct: Decimal = Decimal(0),
) -> PerformanceMetrics:
    metrics = PerformanceMetrics(num_trades=len(trades))
    warnings = metrics.warnings

    if equity_curve:
        final_value = equity_curve[-1][1]
        metrics.total_return = final_value - initial_capital
        metrics.total_return_pct = (
            (metrics.total_return / initial_capital) * Decimal(100) if initial_capital > 0 else None
        )
    else:
        warnings.append("equity_curve is empty — total_return unavailable")

    if trades:
        metrics.cumulative_pnl = sum((t.net_pnl for t in trades), Decimal(0))
        wins = [t for t in trades if t.net_pnl > 0]
        losses = [t for t in trades if t.net_pnl < 0]

        metrics.win_rate = (Decimal(len(wins)) / Decimal(len(trades))) * Decimal(100)
        metrics.loss_rate = (Decimal(len(losses)) / Decimal(len(trades))) * Decimal(100)

        if wins:
            metrics.average_winning_trade = _mean([t.net_pnl for t in wins])
        else:
            warnings.append("no winning trades — average_winning_trade unavailable")
        if losses:
            metrics.average_losing_trade = _mean([t.net_pnl for t in losses])
        else:
            warnings.append("no losing trades — average_losing_trade unavailable")

        if wins and losses:
            gross_profit = sum((t.net_pnl for t in wins), Decimal(0))
            gross_loss = abs(sum((t.net_pnl for t in losses), Decimal(0)))
            metrics.profit_factor = gross_profit / gross_loss if gross_loss > 0 else None
            if metrics.profit_factor is None:
                warnings.append("gross_loss is zero — profit_factor unavailable")
        else:
            warnings.append("profit_factor requires both winning and losing trades — unavailable")

        win_rate_frac = Decimal(len(wins)) / Decimal(len(trades))
        loss_rate_frac = Decimal(len(losses)) / Decimal(len(trades))
        avg_win = metrics.average_winning_trade or Decimal(0)
        avg_loss = metrics.average_losing_trade or Decimal(0)
        metrics.expectancy = (win_rate_frac * avg_win) + (loss_rate_frac * avg_loss)

        durations = [t.holding_duration_seconds for t in trades]
        metrics.average_trade_duration_seconds = sum(durations) / len(durations)
    else:
        warnings.append("no closed trades — win/loss/profit-factor/expectancy metrics unavailable")

    if len(equity_curve) >= 2:
        drawdowns = _drawdown_series(equity_curve)
        metrics.max_drawdown_pct = max(drawdowns)
        metrics.average_drawdown_pct = _mean(drawdowns)

        if (
            metrics.max_drawdown_pct
            and metrics.max_drawdown_pct > 0
            and metrics.total_return is not None
        ):
            metrics.recovery_factor = (
                metrics.total_return / ((metrics.max_drawdown_pct / Decimal(100)) * initial_capital)
                if initial_capital > 0
                else None
            )
        else:
            warnings.append("max_drawdown_pct is zero — recovery_factor unavailable")

        returns = _period_returns(equity_curve)
        if len(returns) >= MIN_RETURNS_FOR_RATIOS:
            stdev = _stdev(returns)
            mean_return = _mean(returns)
            metrics.volatility_pct = stdev * Decimal(100)

            if stdev > 0:
                annualization = Decimal(math.sqrt(periods_per_year))
                rf_per_period = (risk_free_rate_pct / Decimal(100)) / Decimal(periods_per_year)
                metrics.sharpe_ratio = ((mean_return - rf_per_period) / stdev) * annualization
            else:
                warnings.append("return volatility is zero — sharpe_ratio unavailable")

            downside = [r for r in returns if r < 0]
            downside_stdev = (
                _stdev(downside) if len(downside) >= MIN_RETURNS_FOR_RATIOS else Decimal(0)
            )
            if downside_stdev > 0:
                annualization = Decimal(math.sqrt(periods_per_year))
                rf_per_period = (risk_free_rate_pct / Decimal(100)) / Decimal(periods_per_year)
                metrics.sortino_ratio = (
                    (mean_return - rf_per_period) / downside_stdev
                ) * annualization
            else:
                warnings.append(
                    "insufficient downside-return samples (need >= 2 negative periods) — "
                    "sortino_ratio unavailable"
                )

            if (
                metrics.max_drawdown_pct
                and metrics.max_drawdown_pct > 0
                and metrics.total_return_pct is not None
            ):
                metrics.calmar_ratio = metrics.total_return_pct / metrics.max_drawdown_pct
            else:
                warnings.append("max_drawdown_pct is zero — calmar_ratio unavailable")
        else:
            warnings.append(
                f"need >= {MIN_RETURNS_FOR_RATIOS} equity-curve periods for "
                "volatility/sharpe/sortino — unavailable"
            )
    else:
        warnings.append("need >= 2 equity-curve points for drawdown/ratio metrics — unavailable")

    return metrics
