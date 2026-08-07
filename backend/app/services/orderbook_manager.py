"""Order-book state manager.

Owns the distinction between an initial snapshot, an incremental update, the
current state, stale state, and invalid state (task spec §"Order Book").
Exchange-agnostic: the CoinDCX WebSocket manager feeds it canonical
`OrderBook` snapshots/deltas (a delta is an `OrderBook` with `is_snapshot=False`
whose levels are the changed rows only; a level with `quantity == 0` means
"remove this price level" — a common depth-update convention).

Detects: stale updates, invalid prices, negative quantities (already rejected
by the `OrderBookLevel` model itself), timestamp problems, sequence gaps,
duplicate messages. On an unrecoverable problem (sequence gap, invalid data)
the local state is discarded and marked `INVALID` so callers know to
re-subscribe/fetch a fresh snapshot — never serve a book that may be wrong.
"""

from __future__ import annotations

import datetime as dt
from collections import deque
from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum

from app.domain.market import OrderBook, OrderBookLevel


class OrderBookSyncState(str, Enum):
    UNINITIALIZED = "uninitialized"
    SYNCED = "synced"
    STALE = "stale"
    INVALID = "invalid"


@dataclass(frozen=True)
class OrderBookEvent:
    type: str
    detail: str
    at: dt.datetime = field(default_factory=lambda: dt.datetime.now(dt.UTC))


class OrderBookStateManager:
    def __init__(
        self,
        exchange: str,
        symbol: str,
        *,
        stale_after_seconds: float = 10.0,
        max_events: int = 200,
    ):
        self.exchange = exchange
        self.symbol = symbol
        self.stale_after_seconds = stale_after_seconds

        self._bids: dict[Decimal, Decimal] = {}
        self._asks: dict[Decimal, Decimal] = {}
        self._last_sequence: int | None = None
        self._last_update_at: dt.datetime | None = None
        self._state = OrderBookSyncState.UNINITIALIZED
        self._events: deque[OrderBookEvent] = deque(maxlen=max_events)

    @property
    def events(self) -> list[OrderBookEvent]:
        return list(self._events)

    def _record_event(self, type_: str, detail: str) -> None:
        self._events.append(OrderBookEvent(type=type_, detail=detail))

    @property
    def sync_state(self) -> OrderBookSyncState:
        if self._state == OrderBookSyncState.SYNCED and self._last_update_at is not None:
            age = (dt.datetime.now(dt.UTC) - self._last_update_at).total_seconds()
            if age > self.stale_after_seconds:
                return OrderBookSyncState.STALE
        return self._state

    def _check_book(self, book: OrderBook) -> None:
        if book.exchange != self.exchange or book.symbol != self.symbol:
            raise ValueError(
                f"book for {book.exchange}/{book.symbol} does not match manager "
                f"{self.exchange}/{self.symbol}"
            )

    def apply_snapshot(self, book: OrderBook) -> None:
        self._check_book(book)
        self._bids = {lvl.price: lvl.quantity for lvl in book.bids if lvl.price > 0}
        self._asks = {lvl.price: lvl.quantity for lvl in book.asks if lvl.price > 0}
        self._last_sequence = book.sequence
        self._last_update_at = book.timestamp
        self._state = OrderBookSyncState.SYNCED
        self._record_event("snapshot_applied", f"sequence={book.sequence}")

    def invalidate(self, reason: str) -> None:
        self._bids.clear()
        self._asks.clear()
        self._last_sequence = None
        self._last_update_at = None
        self._state = OrderBookSyncState.INVALID
        self._record_event("invalidated", reason)

    def apply_update(self, update: OrderBook) -> bool:
        """Returns True if the update was applied, False if it was rejected
        (stale/duplicate) or triggered an invalidation (sequence gap, bad data)."""
        self._check_book(update)

        if self._state in (OrderBookSyncState.UNINITIALIZED, OrderBookSyncState.INVALID):
            self._record_event(
                "update_rejected_no_snapshot", "update received before a snapshot was applied"
            )
            return False

        if self._last_update_at is not None and update.timestamp < self._last_update_at:
            self._record_event(
                "stale_update_rejected",
                f"update ts {update.timestamp} < last {self._last_update_at}",
            )
            return False

        if update.sequence is not None and self._last_sequence is not None:
            if update.sequence == self._last_sequence:
                self._record_event("duplicate_update_ignored", f"sequence={update.sequence}")
                return False
            if update.sequence < self._last_sequence:
                self._record_event(
                    "stale_update_rejected", f"sequence={update.sequence} < {self._last_sequence}"
                )
                return False
            if update.sequence > self._last_sequence + 1:
                self.invalidate(
                    f"sequence gap: expected {self._last_sequence + 1}, got {update.sequence}"
                )
                return False

        for lvl in (*update.bids, *update.asks):
            if lvl.price <= 0:
                self.invalidate(f"invalid price in update: {lvl.price}")
                return False
            if lvl.quantity < 0:
                self.invalidate(f"negative quantity in update: {lvl.quantity}")
                return False

        for lvl in update.bids:
            if lvl.quantity == 0:
                self._bids.pop(lvl.price, None)
            else:
                self._bids[lvl.price] = lvl.quantity
        for lvl in update.asks:
            if lvl.quantity == 0:
                self._asks.pop(lvl.price, None)
            else:
                self._asks[lvl.price] = lvl.quantity

        if update.sequence is not None:
            self._last_sequence = update.sequence
        self._last_update_at = update.timestamp
        self._state = OrderBookSyncState.SYNCED

        if self._bids and self._asks and max(self._bids) >= min(self._asks):
            self._record_event(
                "crossed_book_detected", f"best_bid={max(self._bids)} best_ask={min(self._asks)}"
            )

        return True

    def current(self) -> OrderBook | None:
        if self._state != OrderBookSyncState.SYNCED or self._last_update_at is None:
            return None
        bids = sorted(
            (OrderBookLevel(price=p, quantity=q) for p, q in self._bids.items()),
            key=lambda lvl: lvl.price,
            reverse=True,
        )
        asks = sorted(
            (OrderBookLevel(price=p, quantity=q) for p, q in self._asks.items()),
            key=lambda lvl: lvl.price,
        )
        return OrderBook(
            exchange=self.exchange,
            symbol=self.symbol,
            bids=bids,
            asks=asks,
            timestamp=self._last_update_at,
            sequence=self._last_sequence,
            is_snapshot=False,
        )
