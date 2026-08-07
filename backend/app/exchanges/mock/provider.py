"""MockExchangeProvider — a fully in-memory `ExchangeProvider` implementation
used by tests (and available for local/dev use without real credentials).

Simulates: markets, ticker, candles, order book, trades, balances, and (via
toggleable flags) connection failures, rate limiting, and malformed
responses, so upstream code (market data service, API layer) can be tested
against realistic failure modes without hitting the network. See
app/exchanges/mock/websocket.py for the paired WebSocket-disconnect simulator.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

from app.domain.errors import (
    DataValidationError,
    InvalidResponseError,
    MarketNotFoundError,
    NetworkError,
)
from app.domain.errors import RateLimitError as ExchangeRateLimitError
from app.domain.exchange import (
    ConnectivityState,
    ExchangeAccount,
    ExchangeBalance,
    ExchangeConnectionStatus,
)
from app.domain.market import (
    Candle,
    CandleInterval,
    Market,
    MarketStatus,
    OrderBook,
    OrderBookLevel,
    Ticker,
    Trade,
    TradeSide,
    interval_to_timedelta,
)

EXCHANGE_NAME = "mock"

_DEFAULT_MARKETS = [
    Market(
        exchange=EXCHANGE_NAME,
        symbol="BTC-USDT",
        exchange_symbol="M-BTC_USDT",
        base_currency="BTC",
        target_currency="USDT",
        min_quantity=Decimal("0.0001"),
        max_quantity=Decimal("100"),
        min_notional=Decimal("10"),
        price_precision=2,
        quantity_precision=6,
        step_size=Decimal("0.0001"),
        order_types=["limit_order", "market_order"],
        status=MarketStatus.ACTIVE,
    ),
    Market(
        exchange=EXCHANGE_NAME,
        symbol="ETH-USDT",
        exchange_symbol="M-ETH_USDT",
        base_currency="ETH",
        target_currency="USDT",
        min_quantity=Decimal("0.001"),
        max_quantity=Decimal("1000"),
        min_notional=Decimal("10"),
        price_precision=2,
        quantity_precision=5,
        step_size=Decimal("0.001"),
        order_types=["limit_order", "market_order"],
        status=MarketStatus.ACTIVE,
    ),
]

_BASE_PRICES = {"BTC-USDT": Decimal("65000"), "ETH-USDT": Decimal("3200")}


class MockExchangeProvider:
    name = EXCHANGE_NAME

    def __init__(self, *, has_credentials: bool = True):
        self._markets = {m.symbol: m for m in _DEFAULT_MARKETS}
        self._has_credentials = has_credentials
        self._status = ExchangeConnectionStatus(
            exchange=self.name,
            rest_state=ConnectivityState.CONNECTED,
            websocket_state=ConnectivityState.UNKNOWN,
            authenticated=has_credentials,
            last_successful_sync=dt.datetime.now(dt.UTC),
        )

        # Failure-injection toggles for tests.
        self.simulate_connection_failure = False
        self.simulate_rate_limit = False
        self.simulate_malformed_response = False
        self.simulate_auth_failure = False

    # --- test helpers ---
    def reset_failure_modes(self) -> None:
        self.simulate_connection_failure = False
        self.simulate_rate_limit = False
        self.simulate_malformed_response = False
        self.simulate_auth_failure = False

    def _maybe_fail(self) -> None:
        if self.simulate_connection_failure:
            raise NetworkError("simulated network failure", exchange=self.name)
        if self.simulate_rate_limit:
            raise ExchangeRateLimitError(
                "simulated rate limit", exchange=self.name, retry_after_seconds=1.0
            )
        if self.simulate_malformed_response:
            raise InvalidResponseError("simulated malformed response", exchange=self.name)

    def _require_market(self, symbol: str) -> Market:
        market = self._markets.get(symbol)
        if market is None:
            raise MarketNotFoundError(symbol, exchange=self.name)
        return market

    # --- ExchangeProvider ---
    async def get_markets(self) -> list[Market]:
        self._maybe_fail()
        return list(self._markets.values())

    async def get_market_details(self, symbol: str) -> Market:
        self._maybe_fail()
        return self._require_market(symbol)

    async def get_ticker(self, symbol: str) -> Ticker:
        self._maybe_fail()
        self._require_market(symbol)
        price = _BASE_PRICES.get(symbol, Decimal("1"))
        return Ticker(
            exchange=self.name,
            symbol=symbol,
            last_price=price,
            bid=price * Decimal("0.999"),
            ask=price * Decimal("1.001"),
            high_24h=price * Decimal("1.02"),
            low_24h=price * Decimal("0.98"),
            volume_24h=Decimal("1000"),
            change_24h_pct=Decimal("1.5"),
            timestamp=dt.datetime.now(dt.UTC),
        )

    async def get_tickers(self) -> list[Ticker]:
        self._maybe_fail()
        return [await self.get_ticker(symbol) for symbol in self._markets]

    async def get_order_book(self, symbol: str, depth: int = 50) -> OrderBook:
        self._maybe_fail()
        self._require_market(symbol)
        if self.simulate_malformed_response:
            # negative quantity should be rejected by OrderBookLevel validation
            raise DataValidationError("simulated invalid orderbook data", exchange=self.name)
        price = _BASE_PRICES.get(symbol, Decimal("1"))
        bids = [
            OrderBookLevel(price=price - Decimal(i), quantity=Decimal("1") + Decimal(i))
            for i in range(1, min(depth, 10) + 1)
        ]
        asks = [
            OrderBookLevel(price=price + Decimal(i), quantity=Decimal("1") + Decimal(i))
            for i in range(1, min(depth, 10) + 1)
        ]
        return OrderBook(
            exchange=self.name,
            symbol=symbol,
            bids=bids,
            asks=asks,
            timestamp=dt.datetime.now(dt.UTC),
            sequence=1,
            is_snapshot=True,
        )

    async def get_recent_trades(self, symbol: str, limit: int = 50) -> list[Trade]:
        self._maybe_fail()
        self._require_market(symbol)
        price = _BASE_PRICES.get(symbol, Decimal("1"))
        now = dt.datetime.now(dt.UTC)
        return [
            Trade(
                exchange=self.name,
                symbol=symbol,
                trade_id=str(i),
                price=price + Decimal(i) * Decimal("0.1"),
                quantity=Decimal("0.01"),
                side=TradeSide.BUY if i % 2 == 0 else TradeSide.SELL,
                timestamp=now - dt.timedelta(seconds=i),
            )
            for i in range(min(limit, 20))
        ]

    async def get_candles(
        self, symbol: str, interval: CandleInterval, start: dt.datetime, end: dt.datetime
    ) -> list[Candle]:
        self._maybe_fail()
        self._require_market(symbol)
        price = _BASE_PRICES.get(symbol, Decimal("1"))
        step = interval_to_timedelta(interval)
        candles: list[Candle] = []
        t = start
        i = 0
        while t < end and i < 500:
            o = price + Decimal(i)
            candles.append(
                Candle(
                    exchange=self.name,
                    symbol=symbol,
                    interval=interval,
                    open_time=t,
                    open=o,
                    high=o + Decimal("5"),
                    low=o - Decimal("5"),
                    close=o + Decimal("1"),
                    volume=Decimal("10"),
                )
            )
            t += step
            i += 1
        return candles

    async def get_account_info(self) -> ExchangeAccount:
        self._maybe_fail()
        if self.simulate_auth_failure or not self._has_credentials:
            from app.domain.errors import AuthenticationError

            raise AuthenticationError("simulated authentication failure", exchange=self.name)
        return ExchangeAccount(
            exchange=self.name,
            account_id="mock-account-1",
            email="mock@example.test",
            status="active",
            balances=[],
            synced_at=dt.datetime.now(dt.UTC),
        )

    async def get_balances(self) -> list[ExchangeBalance]:
        self._maybe_fail()
        if self.simulate_auth_failure or not self._has_credentials:
            from app.domain.errors import AuthenticationError

            raise AuthenticationError("simulated authentication failure", exchange=self.name)
        return [
            ExchangeBalance(currency="USDT", available=Decimal("1000"), locked=Decimal("0")),
            ExchangeBalance(currency="BTC", available=Decimal("0.5"), locked=Decimal("0.01")),
        ]

    async def get_connection_status(self) -> ExchangeConnectionStatus:
        if self.simulate_connection_failure:
            return self._status.model_copy(
                update={
                    "rest_state": ConnectivityState.DISCONNECTED,
                    "last_error": "simulated connection failure",
                }
            )
        return self._status

    async def get_server_time(self) -> dt.datetime:
        self._maybe_fail()
        return dt.datetime.now(dt.UTC)
