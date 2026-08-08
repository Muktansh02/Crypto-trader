"""Market Data Service — the single owner of writes to market-data tables
(ARCHITECTURE.md §6: "A single market data service owns writes; all other
services read via repository interfaces"). Consumes normalized canonical
models (from REST polling or the WebSocket manager), validates, samples
high-frequency streams to bound database writes, persists via
`db/repository.py`, updates the Redis hot cache, and feeds the freshness
tracker + order-book state manager.

Sampling policy (task spec §"Database Storage" — avoid unnecessary writes):
- Candles: persisted as received (already the intended granularity).
- Trades: persisted as received, deduplicated on (exchange, symbol, trade_id);
  bounded by the `market_trades` retention policy (90 days — see migration
  0001 / DATABASE.md).
- Ticker: persisted at most once per `ticker_sample_interval_seconds` per
  symbol (default 5s) — the authoritative "latest" value lives in Redis, not
  one DB row per tick.
- Order book: the in-memory `OrderBookStateManager` is updated on every
  message (needed for correctness), but a DB snapshot is only persisted at
  most once per `orderbook_sample_interval_seconds` per symbol.
"""

from __future__ import annotations

import time

from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.logging import get_logger
from app.db import repository as repo
from app.domain.market import Candle, Market, OrderBook, Ticker, Trade
from app.exchanges.base import ExchangeReadOnlyClient
from app.services.cache import RedisCache, orderbook_cache_key, ticker_cache_key
from app.services.market_health import MarketHealthTracker
from app.services.orderbook_manager import OrderBookStateManager

logger = get_logger(__name__)


class MarketDataService:
    def __init__(
        self,
        exchange_client: ExchangeReadOnlyClient,
        session_factory: async_sessionmaker,
        *,
        health: MarketHealthTracker | None = None,
        cache: RedisCache | None = None,
        orderbook_stale_after_seconds: float = 10.0,
        ticker_sample_interval_seconds: float = 5.0,
        orderbook_sample_interval_seconds: float = 5.0,
    ):
        self.exchange_client = exchange_client
        self.session_factory = session_factory
        self.health = health or MarketHealthTracker()
        self.cache = cache
        self.orderbook_stale_after_seconds = orderbook_stale_after_seconds
        self.ticker_sample_interval_seconds = ticker_sample_interval_seconds
        self.orderbook_sample_interval_seconds = orderbook_sample_interval_seconds

        self._orderbook_managers: dict[str, OrderBookStateManager] = {}
        # `None` means "never sampled yet" — deliberately not `0.0`, since
        # `time.monotonic()`'s reference point is undefined (often
        # system-uptime-relative, not epoch-relative) and can itself be
        # smaller than a configured sample interval early after process
        # start, which would wrongly throttle the very first sample.
        self._last_ticker_sample_at: dict[str, float | None] = {}
        self._last_orderbook_sample_at: dict[str, float | None] = {}

    def orderbook_manager(self, symbol: str) -> OrderBookStateManager:
        exchange = self.exchange_client.exchange_name
        if symbol not in self._orderbook_managers:
            self._orderbook_managers[symbol] = OrderBookStateManager(
                exchange, symbol, stale_after_seconds=self.orderbook_stale_after_seconds
            )
        return self._orderbook_managers[symbol]

    async def record_validation_failure(
        self, *, symbol: str | None, source: str, reason: str, raw_payload: dict | None = None
    ) -> None:
        """Public so callers outside this service (e.g. the historical
        downloader) can quarantine a bad record through the same path."""
        exchange = self.exchange_client.exchange_name
        logger.warning(
            "market_data_quarantined",
            exchange=exchange,
            symbol=symbol,
            source=source,
            reason=reason,
        )
        async with self.session_factory() as session:
            await repo.record_data_validation_failure(
                session,
                exchange=exchange,
                symbol=symbol,
                source=source,
                reason=reason,
                raw_payload=raw_payload,
            )
            await session.commit()

    # --- REST-driven ingestion ---

    async def ingest_markets(self) -> int:
        markets: list[Market] = await self.exchange_client.get_markets()
        async with self.session_factory() as session:
            for market in markets:
                await repo.upsert_market(session, market)
            await session.commit()
        return len(markets)

    async def ingest_ticker(self, symbol: str) -> Ticker:
        ticker = await self.exchange_client.get_ticker(symbol)
        await self._handle_ticker(ticker, source="rest")
        return ticker

    # --- event-driven ingestion (fed by the WebSocket manager) ---

    async def handle_trade_event(self, trade: Trade) -> None:
        self.health.record_update(trade.exchange, trade.symbol, "trades")
        async with self.session_factory() as session:
            try:
                await repo.insert_market_trades(session, [trade])
                await session.commit()
            except Exception as exc:  # noqa: BLE001 - one bad row must not break the stream
                await session.rollback()
                logger.warning("trade_persist_failed", symbol=trade.symbol, error=str(exc))

    async def handle_candle_event(self, candle: Candle) -> None:
        self.health.record_update(candle.exchange, candle.symbol, "candles")
        async with self.session_factory() as session:
            try:
                await repo.insert_candles(session, [candle])
                await session.commit()
            except Exception as exc:  # noqa: BLE001
                await session.rollback()
                logger.warning("candle_persist_failed", symbol=candle.symbol, error=str(exc))

    async def handle_orderbook_event(self, book: OrderBook) -> None:
        manager = self.orderbook_manager(book.symbol)
        if book.is_snapshot:
            manager.apply_snapshot(book)
        else:
            manager.apply_update(book)
        self.health.record_update(book.exchange, book.symbol, "orderbook")

        current = manager.current()
        if current is None:
            return

        if self.cache is not None:
            await self.cache.set_json(
                orderbook_cache_key(book.exchange, book.symbol),
                current.model_dump(mode="json"),
                ttl_seconds=int(self.orderbook_stale_after_seconds * 3),
            )

        now = time.monotonic()
        last = self._last_orderbook_sample_at.get(book.symbol)
        if last is not None and now - last < self.orderbook_sample_interval_seconds:
            return
        self._last_orderbook_sample_at[book.symbol] = now
        async with self.session_factory() as session:
            try:
                await repo.insert_order_book_snapshot(session, current)
                await session.commit()
            except Exception as exc:  # noqa: BLE001
                await session.rollback()
                logger.warning(
                    "orderbook_snapshot_persist_failed", symbol=book.symbol, error=str(exc)
                )

    async def _handle_ticker(self, ticker: Ticker, *, source: str) -> None:
        self.health.record_update(ticker.exchange, ticker.symbol, "ticker")

        if self.cache is not None:
            await self.cache.set_json(
                ticker_cache_key(ticker.exchange, ticker.symbol),
                ticker.model_dump(mode="json"),
                ttl_seconds=int(self.ticker_sample_interval_seconds * 6),
            )

        now = time.monotonic()
        last = self._last_ticker_sample_at.get(ticker.symbol)
        if last is not None and now - last < self.ticker_sample_interval_seconds:
            return
        self._last_ticker_sample_at[ticker.symbol] = now
        async with self.session_factory() as session:
            try:
                await repo.insert_ticker_snapshot(session, ticker)
                await session.commit()
            except Exception as exc:  # noqa: BLE001
                await session.rollback()
                logger.warning(
                    "ticker_snapshot_persist_failed",
                    symbol=ticker.symbol,
                    error=str(exc),
                    source=source,
                )
