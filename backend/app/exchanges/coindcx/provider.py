"""CoinDCXProvider — the concrete `ExchangeProvider` implementation for
CoinDCX. Wraps `CoinDCXRestClient` (transport) + `normalize.py` (mapping) and
tracks connection health so `get_connection_status()` is meaningful.

Read-only by construction: no method here places, cancels, or modifies an
order — see app/exchanges/base.py for the architectural boundary.
"""

from __future__ import annotations

import datetime as dt
import time

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.domain.errors import ExchangeError, MarketNotFoundError
from app.domain.exchange import (
    ConnectivityState,
    ExchangeAccount,
    ExchangeBalance,
    ExchangeConnectionStatus,
)
from app.domain.market import Candle, CandleInterval, Market, OrderBook, Ticker, Trade
from app.exchanges.coindcx import constants as c
from app.exchanges.coindcx.client import CoinDCXRestClient
from app.exchanges.coindcx.normalize import (
    normalize_candle,
    normalize_market,
    normalize_orderbook,
    normalize_ticker,
    normalize_trade,
)
from app.services.clock import ClockSkewMonitor
from app.services.rate_limiter import RateLimiterRegistry

logger = get_logger(__name__)

_MARKET_CACHE_TTL_SECONDS = 60.0


class CoinDCXProvider:
    name = "coindcx"

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        api_key: str | None = None,
        api_secret: str | None = None,
        rate_limiters: RateLimiterRegistry | None = None,
    ):
        self._settings = settings or get_settings()
        self._client = CoinDCXRestClient(
            self._settings, rate_limiters=rate_limiters, api_key=api_key, api_secret=api_secret
        )
        self._market_cache: dict[str, Market] = {}
        self._market_cache_loaded_at: float = 0.0
        self._clock = ClockSkewMonitor()

        self._status = ExchangeConnectionStatus(
            exchange=self.name,
            rest_state=ConnectivityState.UNKNOWN,
            websocket_state=ConnectivityState.UNKNOWN,
            authenticated=self._client.has_credentials,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    def update_websocket_state(self, state: ConnectivityState) -> None:
        """Called by the WebSocket manager so REST-derived connection status
        reflects real-time transport health too."""
        self._status = self._status.model_copy(update={"websocket_state": state})

    def _record_success(self) -> None:
        self._status = self._status.model_copy(
            update={
                "rest_state": ConnectivityState.CONNECTED,
                "last_successful_sync": dt.datetime.now(dt.UTC),
                "last_error": None,
                "last_error_at": None,
            }
        )

    def _record_failure(self, error: Exception) -> None:
        self._status = self._status.model_copy(
            update={
                "rest_state": ConnectivityState.DISCONNECTED,
                "last_error": str(error),
                "last_error_at": dt.datetime.now(dt.UTC),
            }
        )

    async def _ensure_market_cache(self, *, force: bool = False) -> None:
        if (
            not force
            and self._market_cache
            and (time.monotonic() - self._market_cache_loaded_at) < _MARKET_CACHE_TTL_SECONDS
        ):
            return
        details = await self._client.get_markets_details()
        cache: dict[str, Market] = {}
        for raw in details:
            try:
                market = normalize_market(raw)
            except Exception as exc:  # noqa: BLE001 - quarantine, don't abort the whole batch
                logger.warning(
                    "market_normalization_failed", error=str(exc), raw_symbol=raw.get("symbol")
                )
                continue
            cache[market.symbol] = market
        if cache:
            self._market_cache = cache
            self._market_cache_loaded_at = time.monotonic()

    async def get_markets(self) -> list[Market]:
        try:
            await self._ensure_market_cache()
            self._record_success()
            return list(self._market_cache.values())
        except ExchangeError as exc:
            self._record_failure(exc)
            raise

    async def get_market_details(self, symbol: str) -> Market:
        await self._ensure_market_cache()
        market = self._market_cache.get(symbol)
        if market is None:
            await self._ensure_market_cache(force=True)
            market = self._market_cache.get(symbol)
        if market is None:
            raise MarketNotFoundError(symbol, exchange=self.name)
        return market

    async def get_ticker(self, symbol: str) -> Ticker:
        market = await self.get_market_details(symbol)
        try:
            all_tickers = await self._client.get_ticker()
        except ExchangeError as exc:
            self._record_failure(exc)
            raise
        self._record_success()
        for raw in all_tickers:
            if (
                raw.get("market") == market.extra.get("coindcx_name")
                or raw.get("market") == market.exchange_symbol
            ):
                return normalize_ticker(raw, market)
        raise MarketNotFoundError(
            symbol, exchange=self.name, details={"reason": "no ticker row for market"}
        )

    async def get_tickers(self) -> list[Ticker]:
        await self._ensure_market_cache()
        try:
            raw_tickers = await self._client.get_ticker()
        except ExchangeError as exc:
            self._record_failure(exc)
            raise
        self._record_success()

        by_native_name: dict[str, Market] = {}
        for market in self._market_cache.values():
            by_native_name[market.exchange_symbol] = market
            native = market.extra.get("coindcx_name")
            if native:
                by_native_name[native] = market

        tickers: list[Ticker] = []
        for raw in raw_tickers:
            matched_market = by_native_name.get(raw.get("market"))
            if matched_market is None:
                continue  # unknown/delisted market in ticker feed — skip, don't fail the batch
            try:
                tickers.append(normalize_ticker(raw, matched_market))
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "ticker_normalization_failed", error=str(exc), market=raw.get("market")
                )
        return tickers

    async def get_order_book(self, symbol: str, depth: int = 50) -> OrderBook:
        market = await self.get_market_details(symbol)
        try:
            raw = await self._client.get_orderbook(market.exchange_symbol)
        except ExchangeError as exc:
            self._record_failure(exc)
            raise
        self._record_success()
        book = normalize_orderbook(raw, symbol=symbol)
        if depth and depth > 0:
            book = book.model_copy(update={"bids": book.bids[:depth], "asks": book.asks[:depth]})
        return book

    async def get_recent_trades(self, symbol: str, limit: int = 50) -> list[Trade]:
        market = await self.get_market_details(symbol)
        try:
            raw_trades = await self._client.get_trade_history(market.exchange_symbol, limit=limit)
        except ExchangeError as exc:
            self._record_failure(exc)
            raise
        self._record_success()
        trades: list[Trade] = []
        for raw in raw_trades:
            try:
                trades.append(normalize_trade(raw, symbol=symbol))
            except Exception as exc:  # noqa: BLE001
                logger.warning("trade_normalization_failed", error=str(exc))
        return trades

    async def get_candles(
        self, symbol: str, interval: CandleInterval, start: dt.datetime, end: dt.datetime
    ) -> list[Candle]:
        market = await self.get_market_details(symbol)
        native_interval = c.interval_to_coindcx(interval)
        start_ms = int(start.timestamp() * 1000)
        end_ms = int(end.timestamp() * 1000)
        try:
            raw_candles = await self._client.get_candles(
                market.exchange_symbol, native_interval, start_ms=start_ms, end_ms=end_ms
            )
        except ExchangeError as exc:
            self._record_failure(exc)
            raise
        self._record_success()
        candles: list[Candle] = []
        for raw in raw_candles:
            try:
                candles.append(normalize_candle(raw, symbol=symbol, interval=interval))
            except Exception as exc:  # noqa: BLE001
                logger.warning("candle_normalization_failed", error=str(exc))
        candles.sort(key=lambda cndl: cndl.open_time)
        return candles

    async def get_account_info(self) -> ExchangeAccount:
        try:
            raw = await self._client.get_user_info()
        except ExchangeError as exc:
            self._record_failure(exc)
            raise
        self._record_success()
        return ExchangeAccount(
            exchange=self.name,
            account_id=str(raw.get("coindcx_id")) if raw.get("coindcx_id") is not None else None,
            email=raw.get("email"),
            status=str(raw.get("status", "unknown")),
            balances=[],
            synced_at=dt.datetime.now(dt.UTC),
        )

    async def get_balances(self) -> list[ExchangeBalance]:
        try:
            raw_balances = await self._client.get_user_balances()
        except ExchangeError as exc:
            self._record_failure(exc)
            raise
        self._record_success()
        balances: list[ExchangeBalance] = []
        for raw in raw_balances:
            try:
                balances.append(
                    ExchangeBalance(
                        currency=str(raw.get("currency", "")).upper(),
                        available=raw.get("balance", 0),
                        locked=raw.get("locked_balance", 0),
                    )
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("balance_normalization_failed", error=str(exc))
        return balances

    async def get_connection_status(self) -> ExchangeConnectionStatus:
        return self._status

    async def get_server_time(self) -> dt.datetime:
        # CoinDCX does not (per last-known-good docs) expose a dedicated public
        # server-time endpoint; a lightweight ticker call is used as a proxy and
        # the local wall clock is recorded against it for skew detection. If a
        # dedicated endpoint is confirmed later, swap the implementation here only.
        await self._client.get_ticker()
        server_time = dt.datetime.now(dt.UTC)
        self._clock.record(server_time)
        return server_time
