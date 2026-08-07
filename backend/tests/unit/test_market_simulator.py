from __future__ import annotations

import datetime as dt
from decimal import Decimal

from app.domain.market import Candle, CandleInterval, OrderBook, OrderBookLevel
from app.domain.trading import OrderSide
from app.execution.market_simulator import (
    QuoteContext,
    evaluate_limit_crossing_bar,
    evaluate_limit_crossing_tick,
    order_book_levels,
    simulate_market_order,
    synthetic_levels_from_candle,
    walk_book,
)
from app.execution.slippage import FixedPercentageSlippageModel


def make_book(bid_levels, ask_levels) -> OrderBook:
    return OrderBook(
        exchange="coindcx",
        symbol="BTC-INR",
        bids=[OrderBookLevel(price=Decimal(p), quantity=Decimal(q)) for p, q in bid_levels],
        asks=[OrderBookLevel(price=Decimal(p), quantity=Decimal(q)) for p, q in ask_levels],
        timestamp=dt.datetime.now(dt.UTC),
    )


def make_candle(*, open_=100, high=105, low=95, close=102, volume=1000) -> Candle:
    now = dt.datetime.now(dt.UTC)
    return Candle(
        exchange="coindcx",
        symbol="BTC-INR",
        interval=CandleInterval.ONE_HOUR,
        open_time=now,
        open=Decimal(open_),
        high=Decimal(high),
        low=Decimal(low),
        close=Decimal(close),
        volume=Decimal(volume),
    )


class TestQuoteContext:
    def test_spread_and_mid(self):
        q = QuoteContext(bid=Decimal(99), ask=Decimal(101))
        assert q.mid == Decimal(100)
        assert q.spread == Decimal(2)
        assert q.spread_pct == Decimal(2)

    def test_bid_ne_ask_not_assumed(self):
        q = QuoteContext(bid=Decimal(99), ask=Decimal(101))
        assert q.bid != q.ask

    def test_reference_price_buy_uses_ask_sell_uses_bid(self):
        q = QuoteContext(bid=Decimal(99), ask=Decimal(101))
        assert q.reference_price(OrderSide.BUY) == Decimal(101)
        assert q.reference_price(OrderSide.SELL) == Decimal(99)

    def test_no_price_raises(self):
        import pytest

        q = QuoteContext(bid=None, ask=None)
        with pytest.raises(ValueError):
            q.reference_price(OrderSide.BUY)


class TestOrderBookWalk:
    def test_order_book_levels_sorted_correctly(self):
        book = make_book([(99, 1), (98, 2)], [(101, 1), (102, 2)])
        buy_levels = order_book_levels(book, OrderSide.BUY)
        assert [lvl.price for lvl in buy_levels] == [Decimal(101), Decimal(102)]
        sell_levels = order_book_levels(book, OrderSide.SELL)
        assert [lvl.price for lvl in sell_levels] == [Decimal(99), Decimal(98)]

    def test_full_fill_within_top_level(self):
        book = make_book([], [(101, 5)])
        levels = order_book_levels(book, OrderSide.BUY)
        legs, filled = walk_book(levels, Decimal(2))
        assert filled == Decimal(2)
        assert legs == [(Decimal(101), Decimal(2))] or (legs[0].price, legs[0].quantity) == (
            Decimal(101),
            Decimal(2),
        )

    def test_partial_fill_when_liquidity_insufficient(self):
        # task spec example: requested 1 BTC, available liquidity 0.3 BTC
        book = make_book([], [(101, Decimal("0.3"))])
        levels = order_book_levels(book, OrderSide.BUY)
        legs, filled = walk_book(levels, Decimal(1))
        assert filled == Decimal("0.3")
        remaining = Decimal(1) - filled
        assert remaining == Decimal("0.7")

    def test_walk_consumes_multiple_levels(self):
        book = make_book([], [(101, 1), (102, 1), (103, 5)])
        levels = order_book_levels(book, OrderSide.BUY)
        legs, filled = walk_book(levels, Decimal("2.5"))
        assert filled == Decimal("2.5")
        assert len(legs) == 3
        assert legs[-1].quantity == Decimal("0.5")


class TestSyntheticLiquidity:
    def test_no_volume_means_no_liquidity(self):
        candle = make_candle(volume=0)
        levels = synthetic_levels_from_candle(candle, OrderSide.BUY)
        assert levels == []

    def test_buy_side_tiers_disperse_toward_high(self):
        candle = make_candle(close=100, high=110, volume=1000)
        levels = synthetic_levels_from_candle(candle, OrderSide.BUY, num_tiers=5)
        prices = [lvl.price for lvl in levels]
        assert prices == sorted(prices)
        assert all(Decimal(100) < p <= Decimal(110) for p in prices)

    def test_sell_side_tiers_disperse_toward_low(self):
        candle = make_candle(close=100, low=90, volume=1000)
        levels = synthetic_levels_from_candle(candle, OrderSide.SELL, num_tiers=5)
        prices = [lvl.price for lvl in levels]
        assert all(Decimal(90) <= p < Decimal(100) for p in prices)

    def test_participation_rate_bounds_total_synthetic_volume(self):
        candle = make_candle(volume=1000)
        levels = synthetic_levels_from_candle(
            candle, OrderSide.BUY, participation_rate=Decimal("0.1"), num_tiers=4
        )
        total = sum((lvl.quantity for lvl in levels), Decimal(0))
        assert total == Decimal(100)  # 10% of 1000


class TestSimulateMarketOrder:
    def test_fallback_fills_full_quantity_when_no_book_or_candle(self):
        quote = QuoteContext(bid=Decimal(99), ask=Decimal(101))
        result = simulate_market_order(
            side=OrderSide.BUY,
            requested_quantity=Decimal(1),
            quote=quote,
            levels=None,
            liquidity_source="fallback_reference_price",
            slippage_model=FixedPercentageSlippageModel(slippage_pct=Decimal(0)),
        )
        assert result.filled_quantity == Decimal(1)
        assert result.remaining_quantity == Decimal(0)
        assert result.average_price == Decimal(101)  # ask, since slippage is zero

    def test_partial_fill_leaves_remaining(self):
        book = make_book([], [(101, Decimal("0.3"))])
        levels = order_book_levels(book, OrderSide.BUY)
        quote = QuoteContext(bid=Decimal(99), ask=Decimal(101))
        result = simulate_market_order(
            side=OrderSide.BUY,
            requested_quantity=Decimal(1),
            quote=quote,
            levels=levels,
            liquidity_source="orderbook",
            slippage_model=FixedPercentageSlippageModel(slippage_pct=Decimal(0)),
        )
        assert result.filled_quantity == Decimal("0.3")
        assert result.remaining_quantity == Decimal("0.7")

    def test_slippage_widens_price_adversely(self):
        book = make_book([], [(101, 10)])
        levels = order_book_levels(book, OrderSide.BUY)
        quote = QuoteContext(bid=Decimal(99), ask=Decimal(101))
        result = simulate_market_order(
            side=OrderSide.BUY,
            requested_quantity=Decimal(1),
            quote=quote,
            levels=levels,
            liquidity_source="orderbook",
            slippage_model=FixedPercentageSlippageModel(slippage_pct=Decimal("0.01")),
        )
        assert result.average_price > result.raw_average_price
        assert (
            result.slippage_cost
            == (result.average_price - result.raw_average_price) * result.filled_quantity
        )

    def test_sell_slippage_lowers_price(self):
        book = make_book([(99, 10)], [])
        levels = order_book_levels(book, OrderSide.SELL)
        quote = QuoteContext(bid=Decimal(99), ask=Decimal(101))
        result = simulate_market_order(
            side=OrderSide.SELL,
            requested_quantity=Decimal(1),
            quote=quote,
            levels=levels,
            liquidity_source="orderbook",
            slippage_model=FixedPercentageSlippageModel(slippage_pct=Decimal("0.01")),
        )
        assert result.average_price < result.raw_average_price

    def test_empty_book_treated_as_fallback_not_zero_liquidity(self):
        # An empty levels list (order book present but genuinely no depth on
        # this side) is documented to behave like `levels=None` — fall back
        # to filling at the reference price rather than stranding the order
        # at zero fill, since the caller already chose to use book-walk
        # simulation and an empty book carries no distinct "wait for
        # liquidity" signal in this model.
        quote = QuoteContext(bid=Decimal(99), ask=Decimal(101))
        result = simulate_market_order(
            side=OrderSide.BUY,
            requested_quantity=Decimal(1),
            quote=quote,
            levels=[],
            liquidity_source="orderbook",
            slippage_model=FixedPercentageSlippageModel(slippage_pct=Decimal(0)),
        )
        assert result.filled_quantity == Decimal(1)
        assert result.liquidity_source == "fallback_reference_price"


class TestLimitCrossing:
    def test_buy_limit_crosses_when_ask_at_or_below_limit(self):
        quote = QuoteContext(bid=Decimal(99), ask=Decimal(100))
        assert evaluate_limit_crossing_tick(
            side=OrderSide.BUY, limit_price=Decimal(100), quote=quote
        ) == Decimal(100)
        assert (
            evaluate_limit_crossing_tick(side=OrderSide.BUY, limit_price=Decimal(99), quote=quote)
            is None
        )

    def test_sell_limit_crosses_when_bid_at_or_above_limit(self):
        quote = QuoteContext(bid=Decimal(100), ask=Decimal(101))
        assert evaluate_limit_crossing_tick(
            side=OrderSide.SELL, limit_price=Decimal(100), quote=quote
        ) == Decimal(100)
        assert (
            evaluate_limit_crossing_tick(side=OrderSide.SELL, limit_price=Decimal(101), quote=quote)
            is None
        )

    def test_bar_driven_buy_limit_no_lookahead(self):
        bar = make_candle(open_=100, high=105, low=98, close=102)
        # limit at 99 was touched (bar low=98 <= 99) -> fills at limit price
        assert evaluate_limit_crossing_bar(
            side=OrderSide.BUY, limit_price=Decimal(99), bar=bar
        ) == Decimal(99)
        # limit at 90 was never touched this bar -> stays open, no future peeking
        assert (
            evaluate_limit_crossing_bar(side=OrderSide.BUY, limit_price=Decimal(90), bar=bar)
            is None
        )

    def test_bar_driven_sell_limit(self):
        bar = make_candle(open_=100, high=105, low=98, close=102)
        assert evaluate_limit_crossing_bar(
            side=OrderSide.SELL, limit_price=Decimal(104), bar=bar
        ) == Decimal(104)
        assert (
            evaluate_limit_crossing_bar(side=OrderSide.SELL, limit_price=Decimal(106), bar=bar)
            is None
        )
