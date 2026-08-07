from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest

from app.domain.trading import Fill, OrderSide
from app.portfolio.ledger import InsufficientBalanceError, VirtualLedger
from app.portfolio.pnl import gross_pnl, net_pnl, return_pct
from app.portfolio.position_engine import increase_position, new_position, reduce_position


def make_fill(side, quantity, price, fee=Decimal(0)) -> Fill:
    return Fill(
        order_id="order-1",
        account_id="acct-1",
        symbol="BTC-INR",
        side=side,
        quantity=Decimal(quantity),
        price=Decimal(price),
        fee=fee,
        executed_at=dt.datetime.now(dt.UTC),
    )


class TestPositionEngine:
    def test_open_position_from_buy(self):
        position = new_position("acct-1", "BTC-INR")
        increase_position(position, make_fill(OrderSide.BUY, 1, 100))
        assert position.quantity == Decimal(1)
        assert position.average_entry_price == Decimal(100)
        assert position.is_open is True

    def test_increase_position_updates_weighted_average(self):
        position = new_position("acct-1", "BTC-INR")
        increase_position(position, make_fill(OrderSide.BUY, 1, 100))
        increase_position(position, make_fill(OrderSide.BUY, 1, 200))
        assert position.quantity == Decimal(2)
        assert position.average_entry_price == Decimal(150)

    def test_reduce_position_computes_realized_pnl(self):
        position = new_position("acct-1", "BTC-INR")
        increase_position(position, make_fill(OrderSide.BUY, 2, 100))
        result = reduce_position(position, make_fill(OrderSide.SELL, 1, 120))
        assert result.realized_pnl == Decimal(20)
        assert result.closed is False
        assert position.quantity == Decimal(1)

    def test_full_close_resets_entry_price(self):
        position = new_position("acct-1", "BTC-INR")
        increase_position(position, make_fill(OrderSide.BUY, 1, 100))
        result = reduce_position(position, make_fill(OrderSide.SELL, 1, 110))
        assert result.closed is True
        assert position.quantity == Decimal(0)
        assert position.average_entry_price == Decimal(0)
        assert position.closed_at is not None

    def test_overselling_rejected(self):
        position = new_position("acct-1", "BTC-INR")
        increase_position(position, make_fill(OrderSide.BUY, 1, 100))
        with pytest.raises(ValueError):
            reduce_position(position, make_fill(OrderSide.SELL, 2, 100))

    def test_wrong_side_rejected(self):
        position = new_position("acct-1", "BTC-INR")
        with pytest.raises(ValueError):
            increase_position(position, make_fill(OrderSide.SELL, 1, 100))


class TestVirtualLedger:
    def test_debit_and_credit(self):
        ledger = VirtualLedger.new_account("acct-1", "INR", Decimal(1000))
        ledger.debit_cash(Decimal(300))
        assert ledger.available_balance == Decimal(700)
        ledger.credit_cash(Decimal(100))
        assert ledger.available_balance == Decimal(800)

    def test_insufficient_balance_raises(self):
        ledger = VirtualLedger.new_account("acct-1", "INR", Decimal(100))
        with pytest.raises(InsufficientBalanceError):
            ledger.debit_cash(Decimal(200))

    def test_lock_and_unlock_cash(self):
        ledger = VirtualLedger.new_account("acct-1", "INR", Decimal(1000))
        ledger.lock_cash(Decimal(400))
        assert ledger.available_balance == Decimal(600)
        assert ledger.locked_balance == Decimal(400)
        ledger.unlock_cash(Decimal(400))
        assert ledger.available_balance == Decimal(1000)
        assert ledger.locked_balance == Decimal(0)

    def test_two_orders_cannot_double_spend_same_balance(self):
        ledger = VirtualLedger.new_account("acct-1", "INR", Decimal(1000))
        ledger.lock_cash(Decimal(700))
        with pytest.raises(InsufficientBalanceError):
            ledger.lock_cash(Decimal(700))  # second order can't reserve funds already reserved

    def test_lock_and_unlock_asset_quantity(self):
        ledger = VirtualLedger.new_account("acct-1", "INR", Decimal(1000))
        ledger.lock_asset("BTC-INR", Decimal("0.5"))
        assert ledger.locked_asset_quantity("BTC-INR") == Decimal("0.5")
        ledger.unlock_asset("BTC-INR", Decimal("0.5"))
        assert ledger.locked_asset_quantity("BTC-INR") == Decimal(0)

    def test_unlock_more_than_locked_rejected(self):
        ledger = VirtualLedger.new_account("acct-1", "INR", Decimal(1000))
        ledger.lock_asset("BTC-INR", Decimal("0.2"))
        with pytest.raises(ValueError):
            ledger.unlock_asset("BTC-INR", Decimal("0.5"))

    def test_snapshot_computes_portfolio_value(self):
        ledger = VirtualLedger.new_account("acct-1", "INR", Decimal(1000))
        position = new_position("acct-1", "BTC-INR")
        increase_position(position, make_fill(OrderSide.BUY, 1, 500))
        ledger.debit_cash(Decimal(500))
        snapshot = ledger.snapshot(positions=[position], current_prices={"BTC-INR": Decimal(600)})
        assert snapshot.cash_value == Decimal(500)
        assert snapshot.asset_value == Decimal(600)
        assert snapshot.portfolio_value == Decimal(1100)
        assert snapshot.unrealized_pnl == Decimal(100)
        assert snapshot.total_return == Decimal(100)
        assert snapshot.return_pct == Decimal(10)

    def test_portfolio_value_never_negative_from_accounting_bug(self):
        ledger = VirtualLedger.new_account("acct-1", "INR", Decimal(100))
        snapshot = ledger.snapshot(positions=[], current_prices={})
        assert snapshot.portfolio_value >= 0


class TestPnL:
    def test_gross_pnl_long(self):
        assert gross_pnl(
            side=OrderSide.BUY,
            entry_price=Decimal(100),
            exit_price=Decimal(120),
            quantity=Decimal(2),
        ) == Decimal(40)

    def test_net_pnl_subtracts_fees_and_slippage(self):
        net = net_pnl(gross=Decimal(100), fees=Decimal(5), slippage=Decimal(3))
        assert net == Decimal(92)

    def test_return_pct_zero_capital_safe(self):
        assert return_pct(total_return=Decimal(10), initial_capital=Decimal(0)) == Decimal(0)
