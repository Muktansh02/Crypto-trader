"""MockWebSocketFeed — a transport-free stand-in for `CoinDCXWebSocketManager`
used in tests to exercise reconnect/backoff and downstream handling without a
real Socket.IO server. Drives the same `ReconnectPolicy`/`ConnectionState`
machinery so state-machine behavior is exercised identically to production.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from app.domain.errors import WebSocketError
from app.domain.market import Candle, OrderBook, Trade
from app.services.reconnect import ConnectionState, ReconnectPolicy

OnTrade = Callable[[Trade], Awaitable[None]]
OnOrderBook = Callable[[OrderBook], Awaitable[None]]
OnCandle = Callable[[Candle], Awaitable[None]]


class MockWebSocketFeed:
    def __init__(
        self,
        *,
        on_trade: OnTrade | None = None,
        on_orderbook: OnOrderBook | None = None,
        on_candle: OnCandle | None = None,
        reconnect_policy: ReconnectPolicy | None = None,
        fail_next_connect: bool = False,
    ):
        self._on_trade = on_trade
        self._on_orderbook = on_orderbook
        self._on_candle = on_candle
        self._reconnect_policy = reconnect_policy or ReconnectPolicy()
        self.fail_next_connect = fail_next_connect
        self.state = ConnectionState.DISCONNECTED
        self.subscriptions: set[str] = set()
        self.reconnect_attempts = 0

    async def connect(self) -> None:
        if self.fail_next_connect:
            self.fail_next_connect = False
            self.state = ConnectionState.DISCONNECTED
            raise WebSocketError("simulated connection failure", exchange="mock")
        self.state = ConnectionState.CONNECTED
        self.reconnect_attempts = 0

    async def disconnect(self, *, simulate_drop: bool = False) -> None:
        self.state = ConnectionState.DISCONNECTED
        if simulate_drop:
            self.reconnect_attempts += 1

    async def subscribe(self, channel: str) -> None:
        self.subscriptions.add(channel)

    async def unsubscribe(self, channel: str) -> None:
        self.subscriptions.discard(channel)

    def next_backoff_delay(self) -> float:
        self.state = ConnectionState.BACKOFF
        return self._reconnect_policy.delay_for_attempt(self.reconnect_attempts or 1)

    async def push_trade(self, trade: Trade) -> None:
        if self._on_trade:
            await self._on_trade(trade)

    async def push_orderbook(self, book: OrderBook) -> None:
        if self._on_orderbook:
            await self._on_orderbook(book)

    async def push_candle(self, candle: Candle) -> None:
        if self._on_candle:
            await self._on_candle(candle)
