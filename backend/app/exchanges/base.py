"""Exchange abstraction. The rest of the application talks to `ExchangeProvider`
(or, preferably, the `ExchangeReadOnlyClient` wrapper) — never to a specific
exchange SDK. CoinDCX is the first implementation
(`app/exchanges/coindcx/provider.py`); a mock implementation exists for tests
(`app/exchanges/mock/provider.py`). Adding a future exchange (Binance, Kraken,
Coinbase) means implementing this Protocol and registering it in
`app/exchanges/registry.py` — no other module should need to change.

READ-ONLY SAFETY (mandatory for Phase 4, see task spec):
`ExchangeProvider` intentionally has NO order-placement, cancellation, or any
money-moving method. There is nothing to "disable" — those methods do not
exist on this interface. A future execution capability is sketched in
`ExecutionInterface` below, which is deliberately unimplemented, unregistered,
and not imported by any application wiring in this phase.
"""

from __future__ import annotations

import datetime as dt
from abc import ABC, abstractmethod
from typing import Protocol, runtime_checkable

from app.domain.exchange import ExchangeAccount, ExchangeBalance, ExchangeConnectionStatus
from app.domain.market import Candle, CandleInterval, Market, OrderBook, Ticker, Trade


@runtime_checkable
class ExchangeProvider(Protocol):
    """Read-only exchange data contract. Every method returns canonical
    `app.domain` models — never exchange-native payloads."""

    name: str

    async def get_markets(self) -> list[Market]: ...

    async def get_market_details(self, symbol: str) -> Market: ...

    async def get_ticker(self, symbol: str) -> Ticker: ...

    async def get_tickers(self) -> list[Ticker]: ...

    async def get_order_book(self, symbol: str, depth: int = 50) -> OrderBook: ...

    async def get_recent_trades(self, symbol: str, limit: int = 50) -> list[Trade]: ...

    async def get_candles(
        self,
        symbol: str,
        interval: CandleInterval,
        start: dt.datetime,
        end: dt.datetime,
    ) -> list[Candle]: ...

    async def get_account_info(self) -> ExchangeAccount: ...

    async def get_balances(self) -> list[ExchangeBalance]: ...

    async def get_connection_status(self) -> ExchangeConnectionStatus: ...

    async def get_server_time(self) -> dt.datetime: ...


class AccountData:
    """Aggregate read model returned by `ExchangeReadOnlyClient.get_account_data`."""

    __slots__ = ("account", "balances")

    def __init__(self, account: ExchangeAccount, balances: list[ExchangeBalance]):
        self.account = account
        self.balances = balances


class ExchangeReadOnlyClient:
    """The safety boundary the rest of the application (API layer, market-data
    service, dashboard) should depend on. It forwards exactly the read-only
    methods declared on `ExchangeProvider` and nothing else — even if a future
    concrete provider object also implements `ExecutionInterface`, code that
    only holds an `ExchangeReadOnlyClient` reference has no way to reach it.
    """

    def __init__(self, provider: ExchangeProvider):
        self._provider = provider

    @property
    def exchange_name(self) -> str:
        return self._provider.name

    # --- granular passthrough (matches ExchangeProvider 1:1, read-only) ---
    async def get_markets(self) -> list[Market]:
        return await self._provider.get_markets()

    async def get_market_details(self, symbol: str) -> Market:
        return await self._provider.get_market_details(symbol)

    async def get_ticker(self, symbol: str) -> Ticker:
        return await self._provider.get_ticker(symbol)

    async def get_tickers(self) -> list[Ticker]:
        return await self._provider.get_tickers()

    async def get_order_book(self, symbol: str, depth: int = 50) -> OrderBook:
        return await self._provider.get_order_book(symbol, depth)

    async def get_recent_trades(self, symbol: str, limit: int = 50) -> list[Trade]:
        return await self._provider.get_recent_trades(symbol, limit)

    async def get_candles(
        self, symbol: str, interval: CandleInterval, start: dt.datetime, end: dt.datetime
    ) -> list[Candle]:
        return await self._provider.get_candles(symbol, interval, start, end)

    async def get_server_time(self) -> dt.datetime:
        return await self._provider.get_server_time()

    # --- grouped convenience methods (the conceptual boundary named in the
    # Phase 4 task spec) ---
    async def get_market_data(self, symbol: str) -> tuple[Ticker, OrderBook]:
        return await self._provider.get_ticker(symbol), await self._provider.get_order_book(symbol)

    async def get_account_data(self) -> AccountData:
        return AccountData(
            account=await self._provider.get_account_info(),
            balances=await self._provider.get_balances(),
        )

    async def get_connection_status(self) -> ExchangeConnectionStatus:
        return await self._provider.get_connection_status()


# --- Future execution interface: sketched, unimplemented, NOT wired ---

EXECUTION_ENABLED = False
"""Hard constant, not a runtime-configurable flag. Flipping this to True is
not sufficient to enable trading by itself (see app/core/config.py
`live_trading_enabled`, which is independently clamped) — it exists so a
future phase has one obvious place to start, and so this phase can assert
in tests that it is False."""


class ExecutionInterface(ABC):
    """Future-ready execution contract. No concrete subclass exists in this
    codebase. Do not implement, register, or wire this into `api/` or
    `services/` during Phase 4 — see ROADMAP.md Phases 5 (Risk Engine), 6
    (Execution Engine), and 10 (Decision Pipeline), all of which must exist
    first per ARCHITECTURE.md §1.2 (no single source may trigger a trade)."""

    @abstractmethod
    async def place_order(self, *args, **kwargs):
        raise NotImplementedError("Order execution is not implemented in Phase 4")

    @abstractmethod
    async def cancel_order(self, *args, **kwargs):
        raise NotImplementedError("Order execution is not implemented in Phase 4")

    @abstractmethod
    async def get_order_status(self, *args, **kwargs):
        raise NotImplementedError("Order execution is not implemented in Phase 4")


def get_execution_interface() -> ExecutionInterface:
    """Always raises. There is no code path in this application that calls
    this function — it exists only so the guard is testable."""
    raise RuntimeError(
        "Execution is disabled in this phase. LIVE_TRADING_ENABLED is hard-clamped "
        "to False and no ExecutionInterface implementation is registered."
    )
