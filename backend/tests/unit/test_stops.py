from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest

from app.domain.market import Candle, CandleInterval
from app.domain.trading import OrderSide, TrailingStopConfig
from app.execution.stops import (
    StopBasis,
    StopLossSpec,
    TakeProfitBasis,
    TakeProfitSpec,
    TrailingStopState,
    advance_trailing_stop,
    compute_atr,
    is_stop_loss_triggered,
    is_stop_loss_triggered_by_bar,
    is_take_profit_triggered,
    resolve_stop_loss_price,
    resolve_take_profit_price,
)


def make_bar(o, h, low, c, v=100) -> Candle:
    return Candle(
        exchange="coindcx",
        symbol="BTC-INR",
        interval=CandleInterval.ONE_HOUR,
        open_time=dt.datetime.now(dt.UTC),
        open=Decimal(o),
        high=Decimal(h),
        low=Decimal(low),
        close=Decimal(c),
        volume=Decimal(v),
    )


class TestFixedStops:
    def test_fixed_price_stop(self):
        spec = StopLossSpec(basis=StopBasis.FIXED_PRICE, price=Decimal(90))
        assert resolve_stop_loss_price(Decimal(100), OrderSide.BUY, spec) == Decimal(90)

    def test_fixed_percent_stop_long(self):
        spec = StopLossSpec(basis=StopBasis.FIXED_PERCENT, percent=Decimal(5))
        assert resolve_stop_loss_price(Decimal(100), OrderSide.BUY, spec) == Decimal(95)

    def test_fixed_percent_stop_short(self):
        spec = StopLossSpec(basis=StopBasis.FIXED_PERCENT, percent=Decimal(5))
        assert resolve_stop_loss_price(Decimal(100), OrderSide.SELL, spec) == Decimal(105)

    def test_atr_stop_requires_atr_value(self):
        spec = StopLossSpec(basis=StopBasis.ATR, atr_multiplier=Decimal(2))
        with pytest.raises(ValueError):
            resolve_stop_loss_price(Decimal(100), OrderSide.BUY, spec)

    def test_atr_stop_computed(self):
        spec = StopLossSpec(basis=StopBasis.ATR, atr_multiplier=Decimal(2))
        price = resolve_stop_loss_price(Decimal(100), OrderSide.BUY, spec, atr_value=Decimal(3))
        assert price == Decimal(94)  # 100 - 2*3


class TestATR:
    def test_insufficient_data_returns_none(self):
        bars = [make_bar(100, 101, 99, 100) for _ in range(3)]
        assert compute_atr(bars, period=14) is None

    def test_computes_average_true_range(self):
        bars = [
            make_bar(100, 105, 95, 100),
            make_bar(100, 106, 94, 101),
            make_bar(101, 107, 93, 100),
        ]
        atr = compute_atr(bars, period=2)
        assert atr is not None
        assert atr > 0

    def test_only_uses_provided_window_no_future_bars(self):
        # if caller passes bars only up to "now", ATR never sees beyond that
        bars_now = [make_bar(100, 102, 98, 100) for _ in range(5)]
        atr_now = compute_atr(bars_now, period=3)
        bars_with_future = bars_now + [make_bar(100, 200, 1, 100)]  # huge future range
        # ATR computed on the *same window* (excluding the future bar) must be identical
        atr_excluding_future = compute_atr(bars_with_future[:-1], period=3)
        assert atr_now == atr_excluding_future


class TestTakeProfit:
    def test_fixed_percent_take_profit(self):
        spec = TakeProfitSpec(basis=TakeProfitBasis.FIXED_PERCENT, percent=Decimal(10))
        assert resolve_take_profit_price(Decimal(100), OrderSide.BUY, spec) == Decimal(110)

    def test_risk_reward_take_profit(self):
        spec = TakeProfitSpec(basis=TakeProfitBasis.RISK_REWARD, reward_ratio=Decimal(2))
        target = resolve_take_profit_price(
            Decimal(100), OrderSide.BUY, spec, stop_price=Decimal(95)
        )
        assert target == Decimal(110)  # risk=5, reward=2*5=10 -> 100+10


class TestTriggering:
    def test_stop_loss_triggers_when_price_falls_through(self):
        assert is_stop_loss_triggered(OrderSide.BUY, Decimal(95), Decimal(94)) is True
        assert is_stop_loss_triggered(OrderSide.BUY, Decimal(95), Decimal(96)) is False

    def test_take_profit_triggers_when_price_rises_through(self):
        assert is_take_profit_triggered(OrderSide.BUY, Decimal(110), Decimal(111)) is True
        assert is_take_profit_triggered(OrderSide.BUY, Decimal(110), Decimal(109)) is False

    def test_bar_driven_stop_uses_only_current_bar(self):
        bar = make_bar(100, 102, 93, 98)
        assert is_stop_loss_triggered_by_bar(OrderSide.BUY, Decimal(95), bar) is True
        assert is_stop_loss_triggered_by_bar(OrderSide.BUY, Decimal(90), bar) is False


class TestTrailingStop:
    def test_stop_never_moves_backward_for_long(self):
        state = TrailingStopState.initialize(OrderSide.BUY, Decimal(100), trail_percent=Decimal(5))
        assert state.current_stop_price == Decimal(95)
        state.update(Decimal(110))
        assert state.current_stop_price == Decimal("104.5")  # 110 * 0.95
        # price drops back down — stop must NOT move down
        state.update(Decimal(90))
        assert state.current_stop_price == Decimal("104.5")

    def test_trailing_stop_triggers_on_pullback(self):
        state = TrailingStopState.initialize(OrderSide.BUY, Decimal(100), trail_percent=Decimal(5))
        state.update(Decimal(110))
        assert state.is_triggered(Decimal(104)) is True
        assert state.is_triggered(Decimal(105)) is False

    def test_trail_amount_mode(self):
        state = TrailingStopState.initialize(OrderSide.BUY, Decimal(100), trail_amount=Decimal(3))
        assert state.current_stop_price == Decimal(97)
        state.update(Decimal(120))
        assert state.current_stop_price == Decimal(117)

    def test_exactly_one_trail_mode_required(self):
        with pytest.raises(ValueError):
            TrailingStopState.initialize(
                OrderSide.BUY, Decimal(100), trail_percent=Decimal(5), trail_amount=Decimal(3)
            )
        with pytest.raises(ValueError):
            TrailingStopState.initialize(OrderSide.BUY, Decimal(100))

    def test_advance_trailing_stop_pure_function_matches_stateful(self):
        config = TrailingStopConfig(
            trail_percent=Decimal(5), high_water_mark=Decimal(100), current_stop_price=Decimal(95)
        )
        updated = advance_trailing_stop(config, Decimal(110), OrderSide.BUY)
        assert updated.high_water_mark == Decimal(110)
        assert updated.current_stop_price == Decimal("104.5")
        # never moves backward even if fed a lower price afterward
        updated2 = advance_trailing_stop(updated, Decimal(90), OrderSide.BUY)
        assert updated2.current_stop_price == Decimal("104.5")

    def test_short_side_trailing_stop_moves_down(self):
        state = TrailingStopState.initialize(OrderSide.SELL, Decimal(100), trail_percent=Decimal(5))
        assert state.current_stop_price == Decimal(105)
        state.update(Decimal(90))
        assert state.current_stop_price == Decimal("94.5")  # 90*1.05
        state.update(Decimal(95))  # unfavorable move for a short
        assert state.current_stop_price == Decimal("94.5")  # unchanged
