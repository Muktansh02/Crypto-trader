from __future__ import annotations

import datetime as dt

import pytest

from app.domain.errors import WebSocketError
from app.domain.market import Trade, TradeSide
from app.exchanges.mock.websocket import MockWebSocketFeed
from app.services.reconnect import ConnectionState


@pytest.mark.asyncio
async def test_connect_sets_connected_state():
    feed = MockWebSocketFeed()
    assert feed.state == ConnectionState.DISCONNECTED
    await feed.connect()
    assert feed.state == ConnectionState.CONNECTED


@pytest.mark.asyncio
async def test_fail_next_connect_raises_once_then_succeeds():
    feed = MockWebSocketFeed(fail_next_connect=True)
    with pytest.raises(WebSocketError):
        await feed.connect()
    assert feed.state == ConnectionState.DISCONNECTED
    await feed.connect()
    assert feed.state == ConnectionState.CONNECTED


@pytest.mark.asyncio
async def test_subscribe_unsubscribe():
    feed = MockWebSocketFeed()
    await feed.subscribe("BTC-USDT@trades")
    assert "BTC-USDT@trades" in feed.subscriptions
    await feed.unsubscribe("BTC-USDT@trades")
    assert "BTC-USDT@trades" not in feed.subscriptions


@pytest.mark.asyncio
async def test_disconnect_with_simulated_drop_increments_reconnect_attempts():
    feed = MockWebSocketFeed()
    await feed.connect()
    await feed.disconnect(simulate_drop=True)
    assert feed.state == ConnectionState.DISCONNECTED
    assert feed.reconnect_attempts == 1


def test_next_backoff_delay_enters_backoff_state():
    feed = MockWebSocketFeed()
    delay = feed.next_backoff_delay()
    assert delay >= 0
    assert feed.state == ConnectionState.BACKOFF


@pytest.mark.asyncio
async def test_push_trade_invokes_callback():
    received = []

    async def on_trade(trade):
        received.append(trade)

    feed = MockWebSocketFeed(on_trade=on_trade)
    trade = Trade(
        exchange="mock",
        symbol="BTC-USDT",
        trade_id="1",
        price=100,
        quantity=1,
        side=TradeSide.BUY,
        timestamp=dt.datetime.now(dt.UTC),
    )
    await feed.push_trade(trade)
    assert received == [trade]
