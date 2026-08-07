from __future__ import annotations

import datetime as dt
from decimal import Decimal

from app.backtesting.metrics import compute_performance_metrics
from app.domain.trading import OrderSide, OrderType, TradeJournalEntry


def make_trade(net_pnl: Decimal, *, opened_hours_ago=2, duration_hours=1) -> TradeJournalEntry:
    now = dt.datetime.now(dt.UTC)
    opened = now - dt.timedelta(hours=opened_hours_ago)
    closed = opened + dt.timedelta(hours=duration_hours)
    gross = net_pnl  # simplify: no fees/slippage in these fixtures
    return TradeJournalEntry(
        account_id="acct-1",
        symbol="BTC-INR",
        side=OrderSide.BUY,
        order_type=OrderType.MARKET,
        entry_price=Decimal(100),
        exit_price=Decimal(100) + net_pnl,
        quantity=Decimal(1),
        gross_pnl=gross,
        fees=Decimal(0),
        slippage=Decimal(0),
        net_pnl=net_pnl,
        opened_at=opened,
        closed_at=closed,
    )


def make_curve(values: list[int]) -> list[tuple[dt.datetime, Decimal]]:
    start = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
    return [(start + dt.timedelta(days=i), Decimal(v)) for i, v in enumerate(values)]


class TestInsufficientDataLabeling:
    def test_no_trades_leaves_trade_metrics_none_with_warning(self):
        metrics = compute_performance_metrics(
            equity_curve=make_curve([1000, 1010]), trades=[], initial_capital=Decimal(1000)
        )
        assert metrics.win_rate is None
        assert metrics.profit_factor is None
        assert any("no closed trades" in w for w in metrics.warnings)

    def test_empty_equity_curve_leaves_return_none(self):
        metrics = compute_performance_metrics(
            equity_curve=[], trades=[], initial_capital=Decimal(1000)
        )
        assert metrics.total_return is None
        assert any("equity_curve is empty" in w for w in metrics.warnings)

    def test_only_winners_leaves_profit_factor_none(self):
        trades = [make_trade(Decimal(10)), make_trade(Decimal(20))]
        metrics = compute_performance_metrics(
            equity_curve=make_curve([1000, 1030]), trades=trades, initial_capital=Decimal(1000)
        )
        assert metrics.profit_factor is None
        assert metrics.average_losing_trade is None
        assert any("profit_factor" in w for w in metrics.warnings)

    def test_single_equity_point_skips_drawdown_and_ratios(self):
        metrics = compute_performance_metrics(
            equity_curve=make_curve([1000]), trades=[], initial_capital=Decimal(1000)
        )
        assert metrics.max_drawdown_pct is None
        assert metrics.sharpe_ratio is None
        assert metrics.sortino_ratio is None


class TestComputedValues:
    def test_win_rate_and_profit_factor(self):
        trades = [
            make_trade(Decimal(100)),
            make_trade(Decimal(-50)),
            make_trade(Decimal(50)),
            make_trade(Decimal(-25)),
        ]
        metrics = compute_performance_metrics(
            equity_curve=make_curve([1000, 1075]), trades=trades, initial_capital=Decimal(1000)
        )
        assert metrics.num_trades == 4
        assert metrics.win_rate == Decimal(50)
        assert metrics.loss_rate == Decimal(50)
        assert metrics.profit_factor == Decimal(150) / Decimal(75)
        assert metrics.cumulative_pnl == Decimal(75)

    def test_max_drawdown_detected(self):
        curve = make_curve([1000, 1200, 900, 1100])
        metrics = compute_performance_metrics(
            equity_curve=curve, trades=[], initial_capital=Decimal(1000)
        )
        # drawdown from peak 1200 to 900 = 25%
        assert metrics.max_drawdown_pct == Decimal(25)

    def test_total_return_pct(self):
        curve = make_curve([1000, 1100])
        metrics = compute_performance_metrics(
            equity_curve=curve, trades=[], initial_capital=Decimal(1000)
        )
        assert metrics.total_return == Decimal(100)
        assert metrics.total_return_pct == Decimal(10)

    def test_expectancy_is_weighted_average(self):
        trades = [make_trade(Decimal(100)), make_trade(Decimal(-50))]
        metrics = compute_performance_metrics(
            equity_curve=make_curve([1000, 1050]), trades=trades, initial_capital=Decimal(1000)
        )
        # 0.5*100 + 0.5*(-50) = 25
        assert metrics.expectancy == Decimal(25)

    def test_never_fabricates_sharpe_with_zero_volatility(self):
        # constant equity curve -> zero volatility -> sharpe must be None,
        # not divide-by-zero garbage
        curve = make_curve([1000, 1000, 1000, 1000])
        metrics = compute_performance_metrics(
            equity_curve=curve, trades=[], initial_capital=Decimal(1000)
        )
        assert metrics.sharpe_ratio is None
        assert any("volatility is zero" in w for w in metrics.warnings)
