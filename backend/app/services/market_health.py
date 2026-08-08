"""Market-data health/freshness registry (task spec §"Market Data Freshness").

In-memory, process-local tracker of "when did we last see data for
(exchange, symbol, stream)". Anything downstream (dashboard, and — in a
future phase — strategy/execution code) must consult this rather than
assuming a cached value is current. Nothing here writes to the database;
persistence of the underlying data is `market_data_service.py`'s job, this
is purely a health signal.
"""

from __future__ import annotations

import datetime as dt

from app.domain.health import DataQuality, StreamHealth


class MarketHealthTracker:
    def __init__(self, stale_after_seconds: float = 30.0):
        self.stale_after_seconds = stale_after_seconds
        self._entries: dict[tuple[str, str, str], StreamHealth] = {}

    def record_update(self, exchange: str, symbol: str, stream: str) -> None:
        key = (exchange, symbol, stream)
        existing = self._entries.get(key)
        self._entries[key] = StreamHealth(
            exchange=exchange,
            symbol=symbol,
            stream=stream,
            last_update_at=dt.datetime.now(dt.UTC),
            connected=existing.connected if existing is not None else True,
        ).with_staleness(self.stale_after_seconds)

    def record_connection_state(
        self, exchange: str, symbol: str, stream: str, connected: bool
    ) -> None:
        key = (exchange, symbol, stream)
        existing = self._entries.get(key)
        base = existing or StreamHealth(exchange=exchange, symbol=symbol, stream=stream)
        self._entries[key] = base.model_copy(update={"connected": connected}).with_staleness(
            self.stale_after_seconds
        )

    def get(self, exchange: str, symbol: str, stream: str) -> StreamHealth:
        key = (exchange, symbol, stream)
        entry = self._entries.get(key)
        if entry is None:
            return StreamHealth(
                exchange=exchange, symbol=symbol, stream=stream, quality=DataQuality.UNKNOWN
            )
        return entry.with_staleness(self.stale_after_seconds)

    def all(self) -> list[StreamHealth]:
        return [entry.with_staleness(self.stale_after_seconds) for entry in self._entries.values()]
