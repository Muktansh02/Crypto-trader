"""Extended performance analytics beyond `app.backtesting.metrics` (task
spec §"Drawdown Analysis"/"Tail Risk"/"Trade Distribution"/"Profit
Concentration"). Reuses `compute_performance_metrics` for the core suite
(Sharpe/Sortino/Calmar/win-rate/etc.) rather than recomputing it — this
module only adds what that one deliberately doesn't cover.

Same convention throughout: a metric that needs a minimum sample size that
isn't met is `None` with a `warnings` note, never fabricated (mirrors
`app.backtesting.metrics`'s own documented rule)."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal

from app.backtesting.metrics import PerformanceMetrics, compute_performance_metrics
from app.domain.trading import TradeJournalEntry

MIN_TRADES_FOR_CONCENTRATION = 3
MIN_DRAWDOWNS_FOR_DISTRIBUTION = 1


@dataclass
class DrawdownEpisode:
    peak_time: dt.datetime
    trough_time: dt.datetime
    peak_value: Decimal
    trough_value: Decimal
    drawdown_pct: Decimal
    duration_seconds: float
    recovery_time_seconds: float | None  # None if never recovered by end of series


@dataclass
class TailRiskMetrics:
    worst_day_pct: Decimal | None = None
    worst_week_pct: Decimal | None = None
    worst_trade_pnl: Decimal | None = None
    worst_consecutive_losing_streak_pnl: Decimal | None = None
    worst_consecutive_losing_streak_count: int = 0
    value_at_risk_95_pct: Decimal | None = None  # historical VaR, daily returns
    expected_shortfall_95_pct: Decimal | None = None  # CVaR / average loss beyond VaR
    warnings: list[str] = field(default_factory=list)


@dataclass
class TradeDistributionMetrics:
    returns_per_trade: list[Decimal] = field(default_factory=list)
    holding_periods_seconds: list[float] = field(default_factory=list)
    largest_win: Decimal | None = None
    largest_loss: Decimal | None = None
    profit_concentration_top1_pct: Decimal | None = None  # % of gross profit from best trade
    profit_concentration_top5_pct: Decimal | None = None
    is_profit_concentrated: bool = False  # flag: task spec "fragile" experiment
    warnings: list[str] = field(default_factory=list)


@dataclass
class ExposureMetrics:
    turnover: Decimal | None = None  # sum(|trade notional|) / average portfolio value
    total_fees: Decimal = Decimal(0)
    total_slippage: Decimal = Decimal(0)
    exposure_time_pct: Decimal | None = None  # % of bars with an open position
    capital_utilization_pct: Decimal | None = None  # average deployed fraction of capital


@dataclass
class ExtendedMetrics:
    core: PerformanceMetrics
    drawdown_episodes: list[DrawdownEpisode] = field(default_factory=list)
    top_drawdowns: list[DrawdownEpisode] = field(default_factory=list)
    tail_risk: TailRiskMetrics = field(default_factory=TailRiskMetrics)
    trade_distribution: TradeDistributionMetrics = field(default_factory=TradeDistributionMetrics)
    exposure: ExposureMetrics = field(default_factory=ExposureMetrics)


def _drawdown_episodes(equity_curve: list[tuple[dt.datetime, Decimal]]) -> list[DrawdownEpisode]:
    episodes: list[DrawdownEpisode] = []
    if len(equity_curve) < 2:
        return episodes

    peak_time, peak_value = equity_curve[0]
    in_drawdown = False
    trough_time, trough_value = peak_time, peak_value

    for time, value in equity_curve[1:]:
        if value >= peak_value:
            if in_drawdown:
                drawdown_pct = (
                    ((peak_value - trough_value) / peak_value) * Decimal(100)
                    if peak_value > 0
                    else Decimal(0)
                )
                episodes.append(
                    DrawdownEpisode(
                        peak_time=peak_time,
                        trough_time=trough_time,
                        peak_value=peak_value,
                        trough_value=trough_value,
                        drawdown_pct=drawdown_pct,
                        duration_seconds=(trough_time - peak_time).total_seconds(),
                        recovery_time_seconds=(time - trough_time).total_seconds(),
                    )
                )
                in_drawdown = False
            peak_time, peak_value = time, value
            trough_time, trough_value = time, value
        else:
            in_drawdown = True
            if value < trough_value:
                trough_time, trough_value = time, value

    if in_drawdown:
        drawdown_pct = (
            ((peak_value - trough_value) / peak_value) * Decimal(100)
            if peak_value > 0
            else Decimal(0)
        )
        episodes.append(
            DrawdownEpisode(
                peak_time=peak_time,
                trough_time=trough_time,
                peak_value=peak_value,
                trough_value=trough_value,
                drawdown_pct=drawdown_pct,
                duration_seconds=(trough_time - peak_time).total_seconds(),
                recovery_time_seconds=None,  # never recovered within this series
            )
        )
    return episodes


def _daily_returns(equity_curve: list[tuple[dt.datetime, Decimal]]) -> list[Decimal]:
    """Resamples an (irregularly-spaced, per-fill) equity curve to one
    value per UTC calendar day (last observation), then computes
    day-over-day returns — used for worst-day/VaR/ES, which are
    conventionally daily-scale statistics."""
    by_day: dict[dt.date, Decimal] = {}
    for time, value in equity_curve:
        by_day[time.date()] = value  # last write per day wins (curve is ascending in time)
    days = sorted(by_day)
    values = [by_day[d] for d in days]
    returns: list[Decimal] = []
    for i in range(1, len(values)):
        if values[i - 1] > 0:
            returns.append((values[i] - values[i - 1]) / values[i - 1] * Decimal(100))
    return returns


def _weekly_returns(equity_curve: list[tuple[dt.datetime, Decimal]]) -> list[Decimal]:
    by_week: dict[tuple[int, int], Decimal] = {}
    for time, value in equity_curve:
        iso = time.isocalendar()
        by_week[(iso[0], iso[1])] = value
    weeks = sorted(by_week)
    values = [by_week[w] for w in weeks]
    returns: list[Decimal] = []
    for i in range(1, len(values)):
        if values[i - 1] > 0:
            returns.append((values[i] - values[i - 1]) / values[i - 1] * Decimal(100))
    return returns


def _historical_var_es(
    returns_pct: list[Decimal], *, confidence: Decimal = Decimal("0.95")
) -> tuple[Decimal | None, Decimal | None]:
    """Historical (non-parametric) Value-at-Risk / Expected Shortfall on a
    return series, expressed as a positive percentage loss. Explicitly an
    *approximation* from a limited historical sample, not a probabilistic
    guarantee (task spec §"Tail Risk": "Do not present estimates as
    guarantees")."""
    if len(returns_pct) < 20:
        return None, None
    ordered = sorted(returns_pct)
    tail_fraction = Decimal(1) - confidence
    cutoff_index = max(0, int(len(ordered) * tail_fraction) - 1)
    var = -ordered[cutoff_index]
    tail_losses = ordered[: cutoff_index + 1]
    es = -(sum(tail_losses, Decimal(0)) / Decimal(len(tail_losses))) if tail_losses else None
    return var, es


def compute_tail_risk(
    equity_curve: list[tuple[dt.datetime, Decimal]], trades: list[TradeJournalEntry]
) -> TailRiskMetrics:
    metrics = TailRiskMetrics()
    daily = _daily_returns(equity_curve)
    weekly = _weekly_returns(equity_curve)

    if daily:
        metrics.worst_day_pct = min(daily)
    else:
        metrics.warnings.append("insufficient equity history for worst_day_pct")
    if weekly:
        metrics.worst_week_pct = min(weekly)
    else:
        metrics.warnings.append("insufficient equity history for worst_week_pct")

    if trades:
        metrics.worst_trade_pnl = min(t.net_pnl for t in trades)
        streak_pnl = Decimal(0)
        streak_count = 0
        worst_streak_pnl = Decimal(0)
        worst_streak_count = 0
        for t in trades:
            if t.net_pnl < 0:
                streak_pnl += t.net_pnl
                streak_count += 1
                if streak_pnl < worst_streak_pnl:
                    worst_streak_pnl = streak_pnl
                    worst_streak_count = streak_count
            else:
                streak_pnl = Decimal(0)
                streak_count = 0
        metrics.worst_consecutive_losing_streak_pnl = (
            worst_streak_pnl if worst_streak_count else None
        )
        metrics.worst_consecutive_losing_streak_count = worst_streak_count
    else:
        metrics.warnings.append("no trades — worst_trade/losing-streak metrics unavailable")

    var95, es95 = _historical_var_es(daily)
    metrics.value_at_risk_95_pct = var95
    metrics.expected_shortfall_95_pct = es95
    if var95 is None:
        metrics.warnings.append("need >= 20 daily-return samples for VaR/ES — unavailable")

    return metrics


def compute_trade_distribution(trades: list[TradeJournalEntry]) -> TradeDistributionMetrics:
    metrics = TradeDistributionMetrics()
    if not trades:
        metrics.warnings.append("no trades — trade distribution metrics unavailable")
        return metrics

    metrics.returns_per_trade = [t.net_pnl for t in trades]
    metrics.holding_periods_seconds = [t.holding_duration_seconds for t in trades]
    metrics.largest_win = max((t.net_pnl for t in trades), default=None)
    metrics.largest_loss = min((t.net_pnl for t in trades), default=None)

    if len(trades) < MIN_TRADES_FOR_CONCENTRATION:
        metrics.warnings.append(
            f"need >= {MIN_TRADES_FOR_CONCENTRATION} trades for profit-concentration analysis"
        )
        return metrics

    winners = sorted((t.net_pnl for t in trades if t.net_pnl > 0), reverse=True)
    gross_profit = sum(winners, Decimal(0))
    if gross_profit > 0 and winners:
        metrics.profit_concentration_top1_pct = (winners[0] / gross_profit) * Decimal(100)
        top5 = sum(winners[:5], Decimal(0))
        metrics.profit_concentration_top5_pct = (top5 / gross_profit) * Decimal(100)
        # Task spec §"Profit Concentration": flag fragility when total
        # profit depends on a small number of trades.
        metrics.is_profit_concentrated = metrics.profit_concentration_top1_pct >= Decimal(50) or (
            metrics.profit_concentration_top5_pct is not None
            and metrics.profit_concentration_top5_pct >= Decimal(80)
        )
    else:
        metrics.warnings.append("no winning trades — profit-concentration metrics unavailable")

    return metrics


def compute_exposure(
    equity_curve: list[tuple[dt.datetime, Decimal]],
    trades: list[TradeJournalEntry],
    *,
    total_fees: Decimal,
    total_slippage: Decimal,
    exposure_flags: list[bool] | None = None,
    allocated_fractions: list[Decimal] | None = None,
) -> ExposureMetrics:
    metrics = ExposureMetrics(total_fees=total_fees, total_slippage=total_slippage)

    if trades and equity_curve:
        avg_portfolio_value = sum((v for _, v in equity_curve), Decimal(0)) / Decimal(
            len(equity_curve)
        )
        total_notional = sum((t.quantity * t.exit_price for t in trades), Decimal(0))
        metrics.turnover = (
            (total_notional / avg_portfolio_value) if avg_portfolio_value > 0 else None
        )

    if exposure_flags:
        metrics.exposure_time_pct = (
            Decimal(sum(1 for f in exposure_flags if f)) / Decimal(len(exposure_flags))
        ) * Decimal(100)
    if allocated_fractions:
        metrics.capital_utilization_pct = (
            sum(allocated_fractions, Decimal(0)) / Decimal(len(allocated_fractions))
        ) * Decimal(100)

    return metrics


def compute_extended_metrics(
    *,
    equity_curve: list[tuple[dt.datetime, Decimal]],
    trades: list[TradeJournalEntry],
    initial_capital: Decimal,
    total_fees: Decimal = Decimal(0),
    total_slippage: Decimal = Decimal(0),
    exposure_flags: list[bool] | None = None,
    allocated_fractions: list[Decimal] | None = None,
    periods_per_year: int = 365,
) -> ExtendedMetrics:
    core = compute_performance_metrics(
        equity_curve=equity_curve,
        trades=trades,
        initial_capital=initial_capital,
        periods_per_year=periods_per_year,
    )
    episodes = _drawdown_episodes(equity_curve)
    top_drawdowns = sorted(episodes, key=lambda e: e.drawdown_pct, reverse=True)[:5]

    return ExtendedMetrics(
        core=core,
        drawdown_episodes=episodes,
        top_drawdowns=top_drawdowns,
        tail_risk=compute_tail_risk(equity_curve, trades),
        trade_distribution=compute_trade_distribution(trades),
        exposure=compute_exposure(
            equity_curve,
            trades,
            total_fees=total_fees,
            total_slippage=total_slippage,
            exposure_flags=exposure_flags,
            allocated_fractions=allocated_fractions,
        ),
    )
