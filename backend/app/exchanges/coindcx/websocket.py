"""CoinDCX real-time WebSocket manager (Socket.IO transport, per last-known-good
CoinDCX docs — see constants.py module docstring for the documentation-access
caveat).

Responsibilities (task spec §"WebSocket Architecture"): connect, subscribe/
unsubscribe, parse/validate messages, reconnect with backoff, restore
subscriptions after reconnect, expose connection health, never let a
transport failure crash the application, graceful shutdown.

Conservative design choice (see DECISIONS.md ADR-009): CoinDCX's current
incremental order-book protocol could not be verified against live docs in
this environment. Every order-book push received here is therefore treated
as a full snapshot (`OrderBookStateManager.apply_snapshot`), never as a
partial delta — this is the safe default (worst case: more re-syncs than
strictly necessary) rather than guessing at delta semantics that could
silently corrupt local book state. `OrderBookStateManager.apply_update` is
still implemented and unit-tested for when a confirmed incremental feed is
wired in.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import Enum

import socketio

from app.core.config import Settings
from app.core.logging import get_logger
from app.domain.errors import WebSocketError
from app.domain.market import Candle, CandleInterval, OrderBook, Trade
from app.exchanges.coindcx import constants as c
from app.exchanges.coindcx.normalize import (
    EXCHANGE_NAME,
    normalize_candle,
    normalize_orderbook,
    normalize_trade,
)
from app.services.reconnect import ConnectionState, ReconnectPolicy

logger = get_logger(__name__)


class SubscriptionKind(str, Enum):
    TRADES = "trades"
    ORDERBOOK = "orderbook"
    CANDLES = "candles"


@dataclass(frozen=True)
class Subscription:
    kind: SubscriptionKind
    exchange_symbol: str
    canonical_symbol: str
    interval: CandleInterval | None = None

    @property
    def channel(self) -> str:
        if self.kind == SubscriptionKind.TRADES:
            return c.trades_channel(self.exchange_symbol)
        if self.kind == SubscriptionKind.ORDERBOOK:
            return c.orderbook_channel(self.exchange_symbol)
        if self.kind == SubscriptionKind.CANDLES:
            assert self.interval is not None
            return c.candles_channel(self.exchange_symbol, self.interval)
        raise ValueError(self.kind)

    @property
    def key(self) -> tuple:
        return (self.kind, self.exchange_symbol, self.interval)


@dataclass
class WebSocketMetrics:
    messages_received: int = 0
    messages_dropped: int = 0
    reconnects: int = 0
    connection_errors: int = 0
    subscriptions_active: int = 0

    def as_dict(self) -> dict:
        return {
            "messages_received": self.messages_received,
            "messages_dropped": self.messages_dropped,
            "reconnects": self.reconnects,
            "connection_errors": self.connection_errors,
            "subscriptions_active": self.subscriptions_active,
        }


OnTrade = Callable[[Trade], Awaitable[None]]
OnOrderBook = Callable[[OrderBook], Awaitable[None]]
OnCandle = Callable[[Candle], Awaitable[None]]


class CoinDCXWebSocketManager:
    def __init__(
        self,
        settings: Settings,
        *,
        on_trade: OnTrade | None = None,
        on_orderbook: OnOrderBook | None = None,
        on_candle: OnCandle | None = None,
        reconnect_policy: ReconnectPolicy | None = None,
    ):
        self._settings = settings
        self._on_trade = on_trade
        self._on_orderbook = on_orderbook
        self._on_candle = on_candle
        self._reconnect_policy = reconnect_policy or ReconnectPolicy()

        self._sio = socketio.AsyncClient(reconnection=False)  # we drive reconnection ourselves
        self._state = ConnectionState.DISCONNECTED
        self._subscriptions: dict[tuple, Subscription] = {}
        self.metrics = WebSocketMetrics()
        self._reconnect_attempt = 0
        self._shutting_down = False
        self._connect_lock = asyncio.Lock()

        self._sio.on("connect", self._handle_connect)
        self._sio.on("disconnect", self._handle_disconnect)
        self._sio.on("connect_error", self._handle_connect_error)
        for event_name in c.KNOWN_WS_EVENTS:
            self._sio.on(event_name, self._make_event_handler(event_name))

    @property
    def state(self) -> ConnectionState:
        return self._state

    # --- connection lifecycle ---

    async def connect(self) -> None:
        async with self._connect_lock:
            if self._state == ConnectionState.CONNECTED:
                return
            try:
                await self._sio.connect(
                    self._settings.coindcx_ws_url,
                    namespaces=[c.WS_NAMESPACE],
                    transports=["websocket"],
                )
            except Exception as exc:  # noqa: BLE001 - socketio raises assorted transport errors
                self.metrics.connection_errors += 1
                raise WebSocketError(
                    f"failed to connect to CoinDCX WebSocket: {exc}", exchange=EXCHANGE_NAME
                ) from exc

    async def disconnect(self) -> None:
        self._shutting_down = True
        if self._sio.connected:
            await self._sio.disconnect()
        self._state = ConnectionState.DISCONNECTED

    async def _handle_connect(self) -> None:
        self._state = ConnectionState.CONNECTED
        self._reconnect_attempt = 0
        logger.info("coindcx_ws_connected")
        await self._restore_subscriptions()

    async def _handle_disconnect(self) -> None:
        if self._shutting_down:
            self._state = ConnectionState.DISCONNECTED
            return
        self._state = ConnectionState.DISCONNECTED
        logger.warning("coindcx_ws_disconnected")
        asyncio.create_task(self._reconnect_loop())

    async def _handle_connect_error(self, data=None) -> None:
        self.metrics.connection_errors += 1
        logger.warning("coindcx_ws_connect_error", data=str(data))

    async def _reconnect_loop(self) -> None:
        self._state = ConnectionState.RECONNECTING
        while not self._shutting_down and self._state != ConnectionState.CONNECTED:
            self._reconnect_attempt += 1
            if self._reconnect_policy.exhausted(self._reconnect_attempt):
                logger.error("coindcx_ws_reconnect_exhausted", attempts=self._reconnect_attempt)
                return
            self._state = ConnectionState.BACKOFF
            delay = self._reconnect_policy.delay_for_attempt(self._reconnect_attempt)
            await asyncio.sleep(delay)
            if self._shutting_down:
                return
            self.metrics.reconnects += 1
            try:
                await self.connect()
            except WebSocketError:
                continue  # loop retries with the next backoff delay

    # --- subscriptions ---

    async def subscribe(self, subscription: Subscription) -> None:
        if subscription.key in self._subscriptions:
            return  # duplicate subscription prevention
        self._subscriptions[subscription.key] = subscription
        self.metrics.subscriptions_active = len(self._subscriptions)
        if self._sio.connected:
            await self._emit_join(subscription)

    async def unsubscribe(self, subscription: Subscription) -> None:
        if subscription.key not in self._subscriptions:
            return
        del self._subscriptions[subscription.key]
        self.metrics.subscriptions_active = len(self._subscriptions)
        if self._sio.connected:
            await self._sio.emit(c.WS_EVENT_LEAVE, {"channelName": subscription.channel})

    async def _emit_join(self, subscription: Subscription) -> None:
        await self._sio.emit(c.WS_EVENT_JOIN, {"channelName": subscription.channel})

    async def _restore_subscriptions(self) -> None:
        for subscription in list(self._subscriptions.values()):
            try:
                await self._emit_join(subscription)
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "coindcx_ws_resubscribe_failed", channel=subscription.channel, error=str(exc)
                )

    # --- message handling ---

    def _make_event_handler(self, event_name: str):
        async def handler(payload):
            await self._handle_event(event_name, payload)

        return handler

    def _resolve_subscription(
        self, kind: SubscriptionKind, payload: dict, interval: CandleInterval | None = None
    ) -> Subscription | None:
        """Match an inbound payload to one of our active subscriptions.

        Prefers an explicit pair/symbol/market field in the payload; falls
        back to "the only active subscription of this kind" when the payload
        doesn't identify itself (see module docstring — payload shape for
        this event could not be confirmed against live docs). If neither
        works, the message is dropped and counted rather than mis-attributed.
        """
        candidates = [
            self._subscriptions[k]
            for k in self._subscriptions
            if k[0] == kind and (interval is None or k[2] == interval)
        ]
        for field_name in ("pair", "symbol", "market", "channelName", "s"):
            value = payload.get(field_name)
            if value:
                for sub in candidates:
                    if sub.exchange_symbol == value or sub.channel == value:
                        return sub
        if len(candidates) == 1:
            return candidates[0]
        return None

    async def _handle_event(self, event_name: str, payload) -> None:
        self.metrics.messages_received += 1
        if not isinstance(payload, dict):
            self.metrics.messages_dropped += 1
            logger.warning("coindcx_ws_malformed_payload", ws_event=event_name)
            return

        try:
            if event_name == c.WS_EVENT_NEW_TRADE and self._on_trade is not None:
                sub = self._resolve_subscription(SubscriptionKind.TRADES, payload)
                if sub is None:
                    self.metrics.messages_dropped += 1
                    return
                trade = normalize_trade(payload, symbol=sub.canonical_symbol)
                await self._on_trade(trade)

            elif event_name == c.WS_EVENT_DEPTH_SNAPSHOT and self._on_orderbook is not None:
                sub = self._resolve_subscription(SubscriptionKind.ORDERBOOK, payload)
                if sub is None:
                    self.metrics.messages_dropped += 1
                    return
                book = normalize_orderbook(payload, symbol=sub.canonical_symbol, is_snapshot=True)
                await self._on_orderbook(book)

            elif event_name == c.WS_EVENT_CANDLESTICK and self._on_candle is not None:
                # candle subscriptions are keyed by interval too; try each active interval
                sub = None
                for key, candidate in self._subscriptions.items():
                    if key[0] == SubscriptionKind.CANDLES:
                        matched = self._resolve_subscription(
                            SubscriptionKind.CANDLES, payload, interval=candidate.interval
                        )
                        if matched is not None:
                            sub = matched
                            break
                if sub is None or sub.interval is None:
                    self.metrics.messages_dropped += 1
                    return
                candle = normalize_candle(
                    payload, symbol=sub.canonical_symbol, interval=sub.interval
                )
                await self._on_candle(candle)

            else:
                # Known event, but no handler registered for it, or an event
                # name outside KNOWN_WS_EVENTS reached us — quarantine, don't crash.
                if event_name not in c.KNOWN_WS_EVENTS:
                    self.metrics.messages_dropped += 1
                    logger.info("coindcx_ws_unknown_event", ws_event=event_name)
        except Exception as exc:  # noqa: BLE001 - never let a bad message kill the connection
            self.metrics.messages_dropped += 1
            logger.warning(
                "coindcx_ws_message_handling_failed", ws_event=event_name, error=str(exc)
            )
