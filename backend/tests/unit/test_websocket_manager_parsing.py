from __future__ import annotations

import pytest

from app.core.config import Settings
from app.domain.market import CandleInterval
from app.exchanges.coindcx import constants as c
from app.exchanges.coindcx.websocket import CoinDCXWebSocketManager, Subscription, SubscriptionKind


def _settings() -> Settings:
    return Settings(
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        JWT_SECRET_KEY="x",
        CREDENTIAL_VAULT_MASTER_KEY="y",
    )


@pytest.mark.asyncio
async def test_trade_event_dispatches_to_callback():
    received = []

    async def on_trade(trade):
        received.append(trade)

    mgr = CoinDCXWebSocketManager(_settings(), on_trade=on_trade)
    await mgr.subscribe(
        Subscription(
            SubscriptionKind.TRADES, exchange_symbol="I-BTC_INR", canonical_symbol="BTC-INR"
        )
    )

    await mgr._handle_event(
        c.WS_EVENT_NEW_TRADE,
        {"p": "100", "q": "1", "s": "I-BTC_INR", "T": 1700000000000, "m": True},
    )

    assert len(received) == 1
    assert received[0].symbol == "BTC-INR"
    assert mgr.metrics.messages_received == 1
    assert mgr.metrics.messages_dropped == 0


@pytest.mark.asyncio
async def test_orderbook_event_dispatches_as_snapshot():
    received = []

    async def on_orderbook(book):
        received.append(book)

    mgr = CoinDCXWebSocketManager(_settings(), on_orderbook=on_orderbook)
    await mgr.subscribe(
        Subscription(
            SubscriptionKind.ORDERBOOK, exchange_symbol="I-BTC_INR", canonical_symbol="BTC-INR"
        )
    )

    await mgr._handle_event(
        c.WS_EVENT_DEPTH_SNAPSHOT,
        {
            "bids": {"100": "1"},
            "asks": {"101": "1"},
            "pair": "I-BTC_INR",
            "timestamp": 1700000000000,
        },
    )

    assert len(received) == 1
    assert (
        received[0].is_snapshot is True
    )  # every push treated as a full snapshot (see websocket.py docstring)


@pytest.mark.asyncio
async def test_candle_event_dispatches_with_correct_interval():
    received = []

    async def on_candle(candle):
        received.append(candle)

    mgr = CoinDCXWebSocketManager(_settings(), on_candle=on_candle)
    await mgr.subscribe(
        Subscription(
            SubscriptionKind.CANDLES,
            exchange_symbol="I-BTC_INR",
            canonical_symbol="BTC-INR",
            interval=CandleInterval.ONE_HOUR,
        )
    )

    await mgr._handle_event(
        c.WS_EVENT_CANDLESTICK,
        {
            "pair": "I-BTC_INR",
            "open": "100",
            "high": "110",
            "low": "90",
            "close": "105",
            "volume": "1",
            "time": 1700000000000,
        },
    )

    assert len(received) == 1
    assert received[0].interval == CandleInterval.ONE_HOUR


@pytest.mark.asyncio
async def test_unknown_event_is_quarantined_not_fatal():
    mgr = CoinDCXWebSocketManager(_settings())
    await mgr._handle_event("some-future-event-name", {"whatever": 1})
    assert mgr.metrics.messages_dropped == 1


@pytest.mark.asyncio
async def test_malformed_non_dict_payload_is_dropped():
    mgr = CoinDCXWebSocketManager(_settings())
    await mgr._handle_event(c.WS_EVENT_NEW_TRADE, "not-a-dict")
    assert mgr.metrics.messages_dropped == 1


@pytest.mark.asyncio
async def test_ambiguous_payload_with_multiple_subscriptions_is_dropped():
    received = []

    async def on_trade(trade):
        received.append(trade)

    mgr = CoinDCXWebSocketManager(_settings(), on_trade=on_trade)
    await mgr.subscribe(
        Subscription(
            SubscriptionKind.TRADES, exchange_symbol="I-BTC_INR", canonical_symbol="BTC-INR"
        )
    )
    await mgr.subscribe(
        Subscription(
            SubscriptionKind.TRADES, exchange_symbol="I-ETH_INR", canonical_symbol="ETH-INR"
        )
    )

    # payload identifies no pair/symbol field and there are 2 active trade
    # subscriptions -> cannot safely attribute -> dropped, not mis-attributed.
    await mgr._handle_event(c.WS_EVENT_NEW_TRADE, {"p": "100", "q": "1", "T": 1700000000000})

    assert received == []
    assert mgr.metrics.messages_dropped == 1


@pytest.mark.asyncio
async def test_duplicate_subscription_is_a_no_op():
    mgr = CoinDCXWebSocketManager(_settings())
    sub = Subscription(
        SubscriptionKind.TRADES, exchange_symbol="I-BTC_INR", canonical_symbol="BTC-INR"
    )
    await mgr.subscribe(sub)
    await mgr.subscribe(sub)
    assert mgr.metrics.subscriptions_active == 1


@pytest.mark.asyncio
async def test_bad_message_handling_never_raises():
    async def failing_on_trade(_trade):
        raise RuntimeError("boom")

    mgr = CoinDCXWebSocketManager(_settings(), on_trade=failing_on_trade)
    await mgr.subscribe(
        Subscription(
            SubscriptionKind.TRADES, exchange_symbol="I-BTC_INR", canonical_symbol="BTC-INR"
        )
    )
    # should not raise despite the callback throwing
    await mgr._handle_event(
        c.WS_EVENT_NEW_TRADE, {"p": "100", "q": "1", "s": "I-BTC_INR", "T": 1700000000000}
    )
    assert mgr.metrics.messages_dropped == 1
