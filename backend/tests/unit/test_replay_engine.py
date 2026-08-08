from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest

from app.backtesting.replay import MarketReplayEngine, ReplayState
from app.domain.market import Candle, CandleInterval
from app.domain.trading import OrderSide, OrderType
from app.execution.demo_engine import DemoExecutionEngine, RiskLimits
from app.execution.fees import FeeModel, FeeRate, FeeSchedule
from app.execution.slippage import FixedPercentageSlippageModel
from app.portfolio.ledger import VirtualLedger
from app.risk.interface import BasicDemoRiskGate


def make_candles(prices: list[int], *, symbol="BTC-INR") -> list[Candle]:
    start = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
    candles = []
    for i, price in enumerate(prices):
        candles.append(
            Candle(
                exchange="coindcx",
                symbol=symbol,
                interval=CandleInterval.ONE_HOUR,
                open_time=start + dt.timedelta(hours=i),
                open=Decimal(price),
                high=Decimal(price + 2),
                low=Decimal(price - 2),
                close=Decimal(price),
                volume=Decimal(1000),
            )
        )
    return candles


def make_engine() -> DemoExecutionEngine:
    return DemoExecutionEngine(
        fee_model=FeeModel(
            FeeSchedule(default=FeeRate(maker_bps=Decimal(0), taker_bps=Decimal(0)))
        ),
        slippage_model=FixedPercentageSlippageModel(slippage_pct=Decimal(0)),
        risk_gate=BasicDemoRiskGate(),
    )


def buy_on_first_bar(replay_engine, state, bar):
    if replay_engine.cursor_index != 0:
        return None
    order = replay_engine.engine.create_order(
        account_id=state.account_id,
        symbol=replay_engine.symbol,
        side=OrderSide.BUY,
        order_type=OrderType.MARKET,
        quantity=Decimal(1),
    )
    ctx = replay_engine._context_for_bar(bar)
    position = state.position_for(replay_engine.symbol)
    outcome = replay_engine.engine.submit_order(
        order,
        ledger=state.ledger,
        position=position,
        ctx=ctx,
        limits=replay_engine.limits,
        open_position_count=0,
    )
    state.fills.extend(outcome.fills)
    state.journal.extend(outcome.journal_entries)
    return [outcome.order] if not outcome.order.is_terminal else []


class TestNoLookAhead:
    def test_window_never_exceeds_cursor(self):
        # window() is the only way an on_bar hook (a future strategy) may
        # see history — assert it grows by exactly one candle per bar and
        # never contains a bar beyond the one currently being processed.
        candles = make_candles([100, 101, 102, 103, 104])
        ledger = VirtualLedger.new_account("acct-1", "INR", Decimal(100_000))
        replay_engine = MarketReplayEngine(
            symbol="BTC-INR",
            interval=CandleInterval.ONE_HOUR,
            candles=candles,
            engine=make_engine(),
            limits=RiskLimits(),
            exchange="coindcx",
        )
        state = ReplayState(account_id="acct-1", symbol="BTC-INR", ledger=ledger)

        seen_window_lengths: list[int] = []
        seen_last_closes: list[Decimal] = []

        def capture(_engine, _state, bar):
            seen_window_lengths.append(len(replay_engine.window()))
            seen_last_closes.append(replay_engine.window()[-1].close)
            return None

        replay_engine.run_to_completion(state, on_bar=capture)

        assert seen_window_lengths == list(range(1, len(candles) + 1))
        assert seen_last_closes == [c.close for c in candles]

    def test_finished_replay_returns_none(self):
        candles = make_candles([100, 101])
        ledger = VirtualLedger.new_account("acct-1", "INR", Decimal(100_000))
        replay_engine = MarketReplayEngine(
            symbol="BTC-INR",
            interval=CandleInterval.ONE_HOUR,
            candles=candles,
            engine=make_engine(),
            limits=RiskLimits(),
            exchange="coindcx",
        )
        state = ReplayState(account_id="acct-1", symbol="BTC-INR", ledger=ledger)
        replay_engine.run_to_completion(state)
        assert replay_engine.is_finished
        assert replay_engine.step(state) is None

    def test_rejects_multi_symbol_candles(self):
        candles = make_candles([100], symbol="BTC-INR") + make_candles([200], symbol="ETH-INR")
        with pytest.raises(ValueError):
            MarketReplayEngine(
                symbol="BTC-INR",
                interval=CandleInterval.ONE_HOUR,
                candles=candles,
                engine=make_engine(),
                limits=RiskLimits(),
                exchange="coindcx",
            )


class TestDeterminism:
    def test_same_input_produces_identical_equity_curve(self):
        prices = [100, 102, 98, 105, 110, 95, 90, 120]
        candles = make_candles(prices)

        def run():
            ledger = VirtualLedger.new_account("acct-1", "INR", Decimal(100_000))
            replay_engine = MarketReplayEngine(
                symbol="BTC-INR",
                interval=CandleInterval.ONE_HOUR,
                candles=candles,
                engine=make_engine(),
                limits=RiskLimits(),
                exchange="coindcx",
            )
            state = ReplayState(account_id="acct-1", symbol="BTC-INR", ledger=ledger)
            replay_engine.run_to_completion(state, on_bar=buy_on_first_bar)
            return [v for _, v in state.equity_curve], [t.net_pnl for t in state.journal]

        curve1, journal1 = run()
        curve2, journal2 = run()
        assert curve1 == curve2
        assert journal1 == journal2

    def test_speed_does_not_affect_outcome(self):
        # run_to_completion (used for "max" speed / backtesting) must yield
        # bit-identical results to stepping one bar at a time (what a paced
        # "1x" replay would process, minus the sleeping).
        prices = [100, 101, 99, 103]
        candles = make_candles(prices)

        ledger_a = VirtualLedger.new_account("acct-1", "INR", Decimal(100_000))
        engine_a = MarketReplayEngine(
            symbol="BTC-INR",
            interval=CandleInterval.ONE_HOUR,
            candles=candles,
            engine=make_engine(),
            limits=RiskLimits(),
            exchange="coindcx",
        )
        state_a = ReplayState(account_id="acct-1", symbol="BTC-INR", ledger=ledger_a)
        engine_a.run_to_completion(state_a, on_bar=buy_on_first_bar)

        ledger_b = VirtualLedger.new_account("acct-1", "INR", Decimal(100_000))
        engine_b = MarketReplayEngine(
            symbol="BTC-INR",
            interval=CandleInterval.ONE_HOUR,
            candles=candles,
            engine=make_engine(),
            limits=RiskLimits(),
            exchange="coindcx",
        )
        state_b = ReplayState(account_id="acct-1", symbol="BTC-INR", ledger=ledger_b)
        while engine_b.step(state_b, on_bar=buy_on_first_bar) is not None:
            pass

        assert state_a.equity_curve == state_b.equity_curve


class TestReplayExecutesOrders:
    def test_manual_order_hook_produces_a_fill(self):
        candles = make_candles([100, 101, 102])
        ledger = VirtualLedger.new_account("acct-1", "INR", Decimal(100_000))
        replay_engine = MarketReplayEngine(
            symbol="BTC-INR",
            interval=CandleInterval.ONE_HOUR,
            candles=candles,
            engine=make_engine(),
            limits=RiskLimits(),
            exchange="coindcx",
        )
        state = ReplayState(account_id="acct-1", symbol="BTC-INR", ledger=ledger)
        replay_engine.run_to_completion(state, on_bar=buy_on_first_bar)

        assert len(state.fills) >= 1
        assert state.positions["BTC-INR"].quantity == Decimal(
            1
        )  # bought once on the first bar, never sold
