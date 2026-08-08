from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest

from app.domain.market import Candle, CandleInterval, OrderBook, OrderBookLevel
from app.domain.trading import OrderSide, OrderStatus, OrderType, Position, TrailingStopConfig
from app.execution.demo_engine import DemoExecutionEngine, ExecutionContext, RiskLimits
from app.execution.fees import FeeModel, FeeRate, FeeSchedule
from app.execution.market_simulator import QuoteContext
from app.execution.slippage import FixedPercentageSlippageModel
from app.portfolio.ledger import VirtualLedger
from app.portfolio.position_engine import new_position
from app.risk.interface import BasicDemoRiskGate


def make_book(bid_levels, ask_levels) -> OrderBook:
    return OrderBook(
        exchange="coindcx",
        symbol="BTC-INR",
        bids=[OrderBookLevel(price=Decimal(p), quantity=Decimal(q)) for p, q in bid_levels],
        asks=[OrderBookLevel(price=Decimal(p), quantity=Decimal(q)) for p, q in ask_levels],
        timestamp=dt.datetime.now(dt.UTC),
    )


def make_candle(*, open_=100, high=105, low=95, close=102, volume=1000) -> Candle:
    return Candle(
        exchange="coindcx",
        symbol="BTC-INR",
        interval=CandleInterval.ONE_HOUR,
        open_time=dt.datetime.now(dt.UTC),
        open=Decimal(open_),
        high=Decimal(high),
        low=Decimal(low),
        close=Decimal(close),
        volume=Decimal(volume),
    )


@pytest.fixture
def engine() -> DemoExecutionEngine:
    return DemoExecutionEngine(
        fee_model=FeeModel(
            FeeSchedule(default=FeeRate(maker_bps=Decimal(0), taker_bps=Decimal(0)))
        ),
        slippage_model=FixedPercentageSlippageModel(slippage_pct=Decimal(0)),
        risk_gate=BasicDemoRiskGate(),
    )


@pytest.fixture
def ledger() -> VirtualLedger:
    return VirtualLedger.new_account("acct-1", "INR", Decimal(100_000))


@pytest.fixture
def position() -> Position:
    return new_position("acct-1", "BTC-INR")


@pytest.fixture
def limits() -> RiskLimits:
    return RiskLimits(
        max_position_size_pct=Decimal(100),
        max_open_positions=10,
        max_capital_deployed_pct=Decimal(100),
    )


class TestMarketOrders:
    def test_full_market_buy_fills_immediately(self, engine, ledger, position, limits):
        book = make_book([(99, 10)], [(101, 10)])
        ctx = ExecutionContext(
            exchange="coindcx",
            quote=QuoteContext(bid=Decimal(99), ask=Decimal(101)),
            order_book=book,
        )
        order = engine.create_order(
            account_id="acct-1",
            symbol="BTC-INR",
            side=OrderSide.BUY,
            order_type=OrderType.MARKET,
            quantity=Decimal(1),
        )
        outcome = engine.submit_order(
            order, ledger=ledger, position=position, ctx=ctx, limits=limits, open_position_count=0
        )

        assert outcome.order.status == OrderStatus.FILLED
        assert outcome.order.filled_quantity == Decimal(1)
        assert len(outcome.fills) == 1
        assert position.quantity == Decimal(1)
        assert ledger.available_balance == Decimal(100_000) - Decimal(101)

    def test_partial_fill_leaves_order_open_and_reserves_remainder(
        self, engine, ledger, position, limits
    ):
        book = make_book([], [(101, Decimal("0.3"))])
        ctx = ExecutionContext(
            exchange="coindcx",
            quote=QuoteContext(bid=Decimal(99), ask=Decimal(101)),
            order_book=book,
        )
        order = engine.create_order(
            account_id="acct-1",
            symbol="BTC-INR",
            side=OrderSide.BUY,
            order_type=OrderType.MARKET,
            quantity=Decimal(1),
        )
        outcome = engine.submit_order(
            order, ledger=ledger, position=position, ctx=ctx, limits=limits, open_position_count=0
        )

        assert outcome.order.status == OrderStatus.PARTIALLY_FILLED
        assert outcome.order.filled_quantity == Decimal("0.3")
        assert outcome.order.remaining_quantity == Decimal("0.7")
        # remainder must still be reserved (locked) so it can't double-spend elsewhere
        assert ledger.locked_balance > Decimal(0)

    def test_market_sell_reduces_position_and_credits_cash(self, engine, ledger, position, limits):
        book = make_book([(99, 10)], [(101, 10)])
        buy_ctx = ExecutionContext(
            exchange="coindcx",
            quote=QuoteContext(bid=Decimal(99), ask=Decimal(101)),
            order_book=book,
        )
        buy_order = engine.create_order(
            account_id="acct-1",
            symbol="BTC-INR",
            side=OrderSide.BUY,
            order_type=OrderType.MARKET,
            quantity=Decimal(1),
        )
        engine.submit_order(
            buy_order,
            ledger=ledger,
            position=position,
            ctx=buy_ctx,
            limits=limits,
            open_position_count=0,
        )

        sell_order = engine.create_order(
            account_id="acct-1",
            symbol="BTC-INR",
            side=OrderSide.SELL,
            order_type=OrderType.MARKET,
            quantity=Decimal(1),
        )
        outcome = engine.submit_order(
            sell_order,
            ledger=ledger,
            position=position,
            ctx=buy_ctx,
            limits=limits,
            open_position_count=1,
        )

        assert outcome.order.status == OrderStatus.FILLED
        assert position.quantity == Decimal(0)
        assert len(outcome.journal_entries) == 1
        entry = outcome.journal_entries[0]
        assert entry.net_pnl == entry.gross_pnl - entry.fees - entry.slippage

    def test_filled_quantity_never_exceeds_requested(self, engine, ledger, position, limits):
        book = make_book([], [(101, 100)])
        ctx = ExecutionContext(
            exchange="coindcx",
            quote=QuoteContext(bid=Decimal(99), ask=Decimal(101)),
            order_book=book,
        )
        order = engine.create_order(
            account_id="acct-1",
            symbol="BTC-INR",
            side=OrderSide.BUY,
            order_type=OrderType.MARKET,
            quantity=Decimal(1),
        )
        outcome = engine.submit_order(
            order, ledger=ledger, position=position, ctx=ctx, limits=limits, open_position_count=0
        )
        assert outcome.order.filled_quantity <= outcome.order.requested_quantity


class TestLimitOrders:
    def test_limit_buy_stays_open_when_not_crossed(self, engine, ledger, position, limits):
        ctx = ExecutionContext(
            exchange="coindcx", quote=QuoteContext(bid=Decimal(99), ask=Decimal(101))
        )
        order = engine.create_order(
            account_id="acct-1",
            symbol="BTC-INR",
            side=OrderSide.BUY,
            order_type=OrderType.LIMIT,
            quantity=Decimal(1),
            price=Decimal(90),
        )
        outcome = engine.submit_order(
            order, ledger=ledger, position=position, ctx=ctx, limits=limits, open_position_count=0
        )
        assert outcome.order.status == OrderStatus.OPEN
        assert outcome.order.filled_quantity == Decimal(0)
        # cash for the limit order must be reserved (locked) to prevent double-spend
        assert ledger.locked_balance == Decimal(90)

    def test_limit_buy_fills_when_price_crosses(self, engine, ledger, position, limits):
        ctx = ExecutionContext(
            exchange="coindcx", quote=QuoteContext(bid=Decimal(99), ask=Decimal(100))
        )
        order = engine.create_order(
            account_id="acct-1",
            symbol="BTC-INR",
            side=OrderSide.BUY,
            order_type=OrderType.LIMIT,
            quantity=Decimal(1),
            price=Decimal(100),
        )
        outcome = engine.submit_order(
            order, ledger=ledger, position=position, ctx=ctx, limits=limits, open_position_count=0
        )
        assert outcome.order.status == OrderStatus.FILLED

    def test_cancel_releases_reservation(self, engine, ledger, position, limits):
        ctx = ExecutionContext(
            exchange="coindcx", quote=QuoteContext(bid=Decimal(99), ask=Decimal(101))
        )
        order = engine.create_order(
            account_id="acct-1",
            symbol="BTC-INR",
            side=OrderSide.BUY,
            order_type=OrderType.LIMIT,
            quantity=Decimal(1),
            price=Decimal(90),
        )
        outcome = engine.submit_order(
            order, ledger=ledger, position=position, ctx=ctx, limits=limits, open_position_count=0
        )
        assert ledger.locked_balance == Decimal(90)

        import asyncio

        cancelled = asyncio.run(engine.cancel_order(outcome.order, reason="test", ledger=ledger))
        assert cancelled.status == OrderStatus.CANCELLED
        assert ledger.locked_balance == Decimal(0)
        assert ledger.available_balance == Decimal(100_000)

    def test_cancelled_order_cannot_become_filled(self, engine, ledger, position, limits):
        ctx = ExecutionContext(
            exchange="coindcx", quote=QuoteContext(bid=Decimal(99), ask=Decimal(101))
        )
        order = engine.create_order(
            account_id="acct-1",
            symbol="BTC-INR",
            side=OrderSide.BUY,
            order_type=OrderType.LIMIT,
            quantity=Decimal(1),
            price=Decimal(90),
        )
        engine.submit_order(
            order, ledger=ledger, position=position, ctx=ctx, limits=limits, open_position_count=0
        )

        import asyncio

        asyncio.run(engine.cancel_order(order, reason="test", ledger=ledger))
        crossing_ctx = ExecutionContext(
            exchange="coindcx", quote=QuoteContext(bid=Decimal(80), ask=Decimal(85))
        )
        outcome = engine.evaluate(order, position=position, ledger=ledger, ctx=crossing_ctx)
        assert order.status == OrderStatus.CANCELLED
        assert outcome.fills == []


class TestStopOrders:
    def test_stop_loss_triggers_on_bar(self, engine, ledger, position, limits):
        buy_book = make_book([(99, 10)], [(100, 10)])
        buy_ctx = ExecutionContext(
            exchange="coindcx",
            quote=QuoteContext(bid=Decimal(99), ask=Decimal(100)),
            order_book=buy_book,
        )
        buy_order = engine.create_order(
            account_id="acct-1",
            symbol="BTC-INR",
            side=OrderSide.BUY,
            order_type=OrderType.MARKET,
            quantity=Decimal(1),
        )
        engine.submit_order(
            buy_order,
            ledger=ledger,
            position=position,
            ctx=buy_ctx,
            limits=limits,
            open_position_count=0,
        )
        assert position.quantity == Decimal(1)

        stop_order = engine.create_order(
            account_id="acct-1",
            symbol="BTC-INR",
            side=OrderSide.SELL,
            order_type=OrderType.STOP_LOSS,
            quantity=Decimal(1),
            stop_price=Decimal(95),
        )
        stop_ctx = ExecutionContext(
            exchange="coindcx", quote=QuoteContext(bid=Decimal(99), ask=Decimal(100))
        )
        engine.submit_order(
            stop_order,
            ledger=ledger,
            position=position,
            ctx=stop_ctx,
            limits=limits,
            open_position_count=1,
        )
        assert stop_order.status == OrderStatus.OPEN

        bar = make_candle(open_=98, high=99, low=90, close=93)  # dips through 95
        eval_ctx = ExecutionContext(
            exchange="coindcx",
            quote=QuoteContext(bid=Decimal(93), ask=Decimal(94)),
            current_bar=bar,
            is_bar_driven=True,
        )
        outcome = engine.evaluate(stop_order, position=position, ledger=ledger, ctx=eval_ctx)
        assert stop_order.status == OrderStatus.FILLED
        assert position.quantity == Decimal(0)
        assert len(outcome.fills) == 1

    def test_stop_loss_does_not_trigger_when_price_stays_above(
        self, engine, ledger, position, limits
    ):
        position.quantity = Decimal(1)
        position.average_entry_price = Decimal(100)
        stop_order = engine.create_order(
            account_id="acct-1",
            symbol="BTC-INR",
            side=OrderSide.SELL,
            order_type=OrderType.STOP_LOSS,
            quantity=Decimal(1),
            stop_price=Decimal(90),
        )
        ctx = ExecutionContext(
            exchange="coindcx", quote=QuoteContext(bid=Decimal(99), ask=Decimal(101))
        )
        engine.submit_order(
            stop_order,
            ledger=ledger,
            position=position,
            ctx=ctx,
            limits=limits,
            open_position_count=1,
        )

        bar = make_candle(open_=100, high=105, low=95, close=102)  # stays above stop
        eval_ctx = ExecutionContext(
            exchange="coindcx",
            quote=QuoteContext(bid=Decimal(102), ask=Decimal(103)),
            current_bar=bar,
            is_bar_driven=True,
        )
        outcome = engine.evaluate(stop_order, position=position, ledger=ledger, ctx=eval_ctx)
        assert stop_order.status == OrderStatus.OPEN
        assert outcome.fills == []


class TestTrailingStop:
    def test_trailing_stop_advances_and_triggers(self, engine, ledger, position, limits):
        position.quantity = Decimal(1)
        position.average_entry_price = Decimal(100)
        trailing = TrailingStopConfig(
            trail_percent=Decimal(5), high_water_mark=Decimal(100), current_stop_price=Decimal(95)
        )
        order = engine.create_order(
            account_id="acct-1",
            symbol="BTC-INR",
            side=OrderSide.SELL,
            order_type=OrderType.TRAILING_STOP,
            quantity=Decimal(1),
            trailing_stop=trailing,
        )
        ctx = ExecutionContext(
            exchange="coindcx", quote=QuoteContext(bid=Decimal(99), ask=Decimal(101))
        )
        engine.submit_order(
            order, ledger=ledger, position=position, ctx=ctx, limits=limits, open_position_count=1
        )

        # price rallies to 120 (mid) -> stop should advance to 114 (120*0.95), not trigger
        rally_ctx = ExecutionContext(
            exchange="coindcx", quote=QuoteContext(bid=Decimal(120), ask=Decimal(120))
        )
        outcome = engine.evaluate(order, position=position, ledger=ledger, ctx=rally_ctx)
        assert order.status == OrderStatus.OPEN
        assert order.trailing_stop.current_stop_price == Decimal("114.00")

        # price pulls back through the advanced stop -> triggers
        pullback_ctx = ExecutionContext(
            exchange="coindcx", quote=QuoteContext(bid=Decimal(113), ask=Decimal(113))
        )
        outcome = engine.evaluate(order, position=position, ledger=ledger, ctx=pullback_ctx)
        assert order.status == OrderStatus.FILLED
        assert len(outcome.fills) == 1


class TestPropertyLike:
    def test_multiple_random_partial_fills_never_exceed_requested(
        self, engine, ledger, position, limits
    ):
        book = make_book([], [(101, Decimal("0.1"))])
        ctx = ExecutionContext(
            exchange="coindcx",
            quote=QuoteContext(bid=Decimal(99), ask=Decimal(101)),
            order_book=book,
        )
        order = engine.create_order(
            account_id="acct-1",
            symbol="BTC-INR",
            side=OrderSide.BUY,
            order_type=OrderType.MARKET,
            quantity=Decimal(1),
        )
        engine.submit_order(
            order, ledger=ledger, position=position, ctx=ctx, limits=limits, open_position_count=0
        )

        for _ in range(20):
            engine.evaluate(order, position=position, ledger=ledger, ctx=ctx)
            assert order.filled_quantity <= order.requested_quantity
            if order.is_terminal:
                break
        assert order.status == OrderStatus.FILLED
        assert order.filled_quantity == Decimal(1)
