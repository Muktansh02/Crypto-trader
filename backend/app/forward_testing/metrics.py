"""Forward-test metrics engine (task spec "FORWARD-TEST METRICS" /
"ROLLING METRICS" / "SAMPLE-SIZE AWARENESS" / "MARKET-BY-MARKET" /
"STRATEGY PERFORMANCE" / "REGIME TRACKING").

Reuses `app.backtesting.metrics.compute_performance_metrics` — the same
code path Demo Trading and Backtesting already share (`ARCHITECTURE.md`
§15) — rather than reimplementing Sharpe/Sortino/drawdown/etc. Adds only
what that function doesn't already do: window filtering, per-scope
grouping (market/strategy/regime), and an explicit `insufficient_sample`
flag so a caller never mistakes "not enough trades yet" for "zero
performance" (task spec "Do not fabricate metrics when insufficient data
exists.").
"""

from __future__ import annotations

import datetime as dt
from dataclasses import asdict, dataclass
from decimal import Decimal

from app.backtesting.metrics import PerformanceMetrics, compute_performance_metrics
from app.db.models import DemoPortfolioSnapshot, DemoTrade, ForwardTestDecision
from app.domain.trading import OrderSide, OrderType, TradeJournalEntry

WINDOW_SECONDS: dict[str, float | None] = {
    "24h": 24 * 3600.0,
    "7d": 7 * 24 * 3600.0,
    "30d": 30 * 24 * 3600.0,
    "all": None,
}


def _trade_row_to_journal(row: DemoTrade) -> TradeJournalEntry:
    return TradeJournalEntry(
        trade_id=row.id.hex,
        account_id=row.account_id.hex,
        symbol=row.symbol,
        side=OrderSide(row.side),
        order_type=OrderType(row.order_type),
        entry_price=row.entry_price,
        exit_price=row.exit_price,
        quantity=row.quantity,
        gross_pnl=row.gross_pnl,
        fees=row.fees,
        slippage=row.slippage,
        net_pnl=row.net_pnl,
        strategy_id=row.strategy_id,
        signal_id=row.signal_id,
        opened_at=row.opened_at,
        closed_at=row.closed_at,
        reason=row.reason,
    )


def _equity_curve(snapshots: list[DemoPortfolioSnapshot]) -> list[tuple[dt.datetime, Decimal]]:
    return [(s.time, s.portfolio_value) for s in snapshots]


def _as_utc(value: dt.datetime) -> dt.datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=dt.UTC)


def _filter_since(items: list, *, time_attr: str, since: dt.datetime | None) -> list:
    if since is None:
        return items
    # sqlite (the test/dev backend) does not persist tzinfo even on a
    # `DateTime(timezone=True)` column — normalize before comparing rather
    # than assuming the DB round-trip preserved it.
    since = _as_utc(since)
    return [i for i in items if _as_utc(getattr(i, time_attr)) >= since]


@dataclass
class ScopedMetrics:
    window: str
    scope_type: str
    scope_value: str | None
    sample_size: int
    insufficient_sample: bool
    metrics: dict


def compute_window_metrics(
    *,
    trades: list[DemoTrade],
    snapshots: list[DemoPortfolioSnapshot],
    starting_capital: Decimal,
    window: str,
    now: dt.datetime,
    minimum_sample_size: int,
    scope_type: str = "session",
    scope_value: str | None = None,
) -> ScopedMetrics:
    seconds = WINDOW_SECONDS.get(window)
    since = now - dt.timedelta(seconds=seconds) if seconds is not None else None

    scoped_trades = _filter_since(trades, time_attr="closed_at", since=since)
    scoped_snapshots = _filter_since(snapshots, time_attr="time", since=since)

    insufficient = len(scoped_trades) < minimum_sample_size
    journal_entries = [_trade_row_to_journal(t) for t in scoped_trades]
    equity_curve = _equity_curve(scoped_snapshots)

    result: PerformanceMetrics = compute_performance_metrics(
        equity_curve=equity_curve, trades=journal_entries, initial_capital=starting_capital
    )
    metrics_dict = _metrics_to_json(result)
    if insufficient:
        metrics_dict["insufficient_sample_note"] = (
            f"{len(scoped_trades)} trade(s) < minimum_sample_size={minimum_sample_size} — "
            "ratio metrics (Sharpe/Sortino/win_rate/profit_factor) should be treated as "
            "INSUFFICIENT_SAMPLE, not a reliable estimate."
        )

    return ScopedMetrics(
        window=window,
        scope_type=scope_type,
        scope_value=scope_value,
        sample_size=len(scoped_trades),
        insufficient_sample=insufficient,
        metrics=metrics_dict,
    )


def _metrics_to_json(metrics: PerformanceMetrics) -> dict:
    out = {}
    for key, value in asdict(metrics).items():
        if isinstance(value, Decimal):
            out[key] = float(value)
        else:
            out[key] = value
    return out


def compute_market_breakdown(
    *,
    trades: list[DemoTrade],
    snapshots: list[DemoPortfolioSnapshot],
    starting_capital: Decimal,
    now: dt.datetime,
    minimum_sample_size: int,
) -> list[ScopedMetrics]:
    """Task spec "MARKET-BY-MARKET": "Do not aggregate everything into one
    misleading number." — one `ScopedMetrics` per distinct symbol traded."""
    symbols = sorted({t.symbol for t in trades})
    out = []
    for symbol in symbols:
        symbol_trades = [t for t in trades if t.symbol == symbol]
        out.append(
            compute_window_metrics(
                trades=symbol_trades,
                snapshots=snapshots,
                starting_capital=starting_capital,
                window="all",
                now=now,
                minimum_sample_size=minimum_sample_size,
                scope_type="market",
                scope_value=symbol,
            )
        )
    return out


def compute_strategy_breakdown(
    *,
    trades: list[DemoTrade],
    snapshots: list[DemoPortfolioSnapshot],
    starting_capital: Decimal,
    now: dt.datetime,
    minimum_sample_size: int,
) -> list[ScopedMetrics]:
    strategy_ids = sorted({t.strategy_id for t in trades if t.strategy_id})
    out = []
    for strategy_id in strategy_ids:
        strategy_trades = [t for t in trades if t.strategy_id == strategy_id]
        out.append(
            compute_window_metrics(
                trades=strategy_trades,
                snapshots=snapshots,
                starting_capital=starting_capital,
                window="all",
                now=now,
                minimum_sample_size=minimum_sample_size,
                scope_type="strategy",
                scope_value=strategy_id,
            )
        )
    return out


def compute_regime_decision_breakdown(
    decisions: list[ForwardTestDecision],
) -> dict[str, dict[str, int]]:
    """Lighter-weight than the P&L-based breakdowns above: `demo_trades`
    (closed round-trips) isn't linked to the regime a decision observed at
    entry time, so this reports decision-outcome counts per regime instead
    of Sharpe/drawdown — still answers "does the system behave differently
    by regime" (task spec "REGIME TRACKING") without fabricating a P&L
    number the data model can't actually support yet."""
    out: dict[str, dict[str, int]] = {}
    for d in decisions:
        regime = d.regime or "UNKNOWN"
        bucket = out.setdefault(regime, {})
        bucket[d.outcome] = bucket.get(d.outcome, 0) + 1
    return out
