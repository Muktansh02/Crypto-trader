from __future__ import annotations

import datetime as dt
from decimal import Decimal

from app.domain.trading import OrderSide, OrderType, TradeJournalEntry
from app.research.bootstrap import run_bootstrap
from app.research.monte_carlo import run_monte_carlo


def make_trade(net_pnl: Decimal) -> TradeJournalEntry:
    now = dt.datetime.now(dt.UTC)
    return TradeJournalEntry(
        account_id="acct-1",
        symbol="BTC-USDT",
        side=OrderSide.BUY,
        order_type=OrderType.MARKET,
        entry_price=Decimal(100),
        exit_price=Decimal(100) + net_pnl,
        quantity=Decimal(1),
        gross_pnl=net_pnl,
        fees=Decimal(0),
        slippage=Decimal(0),
        net_pnl=net_pnl,
        opened_at=now,
        closed_at=now + dt.timedelta(hours=1),
    )


def make_trades(pnls: list[int]) -> list[TradeJournalEntry]:
    return [make_trade(Decimal(p)) for p in pnls]


class TestMonteCarloReproducibility:
    def test_same_seed_produces_identical_result(self):
        trades = make_trades([10, -5, 20, -15, 8, -3, 12, -7, 5, -2] * 3)
        result_a = run_monte_carlo(
            trades, initial_capital=Decimal(1000), num_simulations=200, seed=7
        )
        result_b = run_monte_carlo(
            trades, initial_capital=Decimal(1000), num_simulations=200, seed=7
        )
        assert result_a.max_drawdown_pct_p50 == result_b.max_drawdown_pct_p50
        assert result_a.risk_of_ruin_pct == result_b.risk_of_ruin_pct

    def test_different_seed_can_produce_different_result(self):
        trades = make_trades([10, -5, 20, -15, 8, -3, 12, -7, 5, -2] * 3)
        result_a = run_monte_carlo(
            trades, initial_capital=Decimal(1000), num_simulations=200, seed=1
        )
        result_b = run_monte_carlo(
            trades, initial_capital=Decimal(1000), num_simulations=200, seed=2
        )
        # Not a strict guarantee for every possible input, but true for this
        # fixture — demonstrates the seed actually drives the RNG.
        assert (
            result_a.max_drawdown_pct_p50 != result_b.max_drawdown_pct_p50
            or result_a.risk_of_ruin_pct != result_b.risk_of_ruin_pct
        )

    def test_low_trade_count_flags_illustrative_warning(self):
        trades = make_trades([10, -5])
        result = run_monte_carlo(
            trades, initial_capital=Decimal(1000), num_simulations=50, seed=1, min_trades=20
        )
        assert result.warnings


class TestBootstrapReproducibility:
    def test_same_seed_produces_identical_interval(self):
        trades = make_trades([10, -5, 20, -15, 8, -3, 12, -7, 5, -2] * 3)
        result_a = run_bootstrap(trades, num_resamples=300, seed=3)
        result_b = run_bootstrap(trades, num_resamples=300, seed=3)
        assert result_a.mean_return.ci_low == result_b.mean_return.ci_low
        assert result_a.mean_return.ci_high == result_b.mean_return.ci_high

    def test_point_estimate_matches_plain_mean(self):
        import statistics

        pnls = [10, -5, 20, -15, 8]
        trades = make_trades(pnls)
        result = run_bootstrap(trades, num_resamples=100, seed=1)
        assert result.mean_return.point_estimate == statistics.mean(float(p) for p in pnls)
