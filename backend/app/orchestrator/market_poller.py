"""Market data polling loop. `CoinDCXProvider`/`MockExchangeProvider` expose
only REST candle fetches (no WebSocket candle stream is wired into this
trunk yet — see `docs/autonomous-demo.md` §"Known Limitations"), so this
polls `ExchangeReadOnlyClient.get_candles` on an interval and detects newly
-closed candles by tracking the last-seen close time per (market,
timeframe) — the same "don't treat an unfinished candle as finalized" rule
`app.decision_pipeline.candle_adapter` enforces.

`detect_new_closed_candles` is a pure function (no I/O, no sleep) so the
dedup logic is unit-testable without a real or mocked exchange — see
`tests/unit/orchestrator/test_market_poller.py`.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging

from app.decision_pipeline.candle_adapter import (
    closed_strategy_candles,
    timeframe_to_interval,
)
from app.domain.market import Candle as ExchangeCandle
from app.exchanges.base import ExchangeReadOnlyClient
from app.strategies.market_types import Candle as StrategyCandle
from app.strategies.market_types import Timeframe

logger = logging.getLogger(__name__)

_HISTORY_LOOKBACK_CANDLES = 250  # enough warm-up for every reference strategy's indicators


def detect_new_closed_candles(
    candles: list[ExchangeCandle],
    *,
    as_of: dt.datetime,
    last_seen_close_time: dt.datetime | None,
) -> tuple[list[StrategyCandle], dt.datetime | None]:
    """Pure dedup logic: returns (all closed candles up to `as_of`, the new
    high-water-mark close time to remember) — callers only act on the
    returned candles if the high-water-mark actually advanced, which is how
    duplicate market events are suppressed (never re-run a strategy twice
    for the same closed candle)."""
    closed = closed_strategy_candles(candles, as_of=as_of)
    if not closed:
        return [], last_seen_close_time
    newest = closed[-1].close_time
    if last_seen_close_time is not None and newest <= last_seen_close_time:
        return [], last_seen_close_time
    return closed, newest


class MarketPoller:
    """One instance per (market, timeframe). `run_forever()` is a thin
    asyncio loop around `poll_once()`, which does the actual I/O + dedup —
    tests exercise `poll_once()` / `detect_new_closed_candles()` directly,
    never the sleep loop."""

    def __init__(
        self,
        *,
        market_client: ExchangeReadOnlyClient,
        market: str,
        timeframe: Timeframe,
        poll_interval_seconds: float,
    ) -> None:
        self._client = market_client
        self.market = market
        self.timeframe = timeframe
        self._poll_interval = poll_interval_seconds
        self._last_seen_close_time: dt.datetime | None = None
        self._stopped = asyncio.Event()

    @property
    def last_seen_close_time(self) -> dt.datetime | None:
        return self._last_seen_close_time

    async def poll_once(self, *, as_of: dt.datetime | None = None) -> list[StrategyCandle]:
        now = as_of or dt.datetime.now(dt.UTC)
        interval = timeframe_to_interval(self.timeframe)
        lookback = self.timeframe.seconds * _HISTORY_LOOKBACK_CANDLES
        start = now - dt.timedelta(seconds=lookback)
        try:
            raw = await self._client.get_candles(self.market, interval, start, now)
        except Exception:  # noqa: BLE001 - a transient fetch failure must not crash the poller
            logger.warning("market_poll_failed", extra={"market": self.market}, exc_info=True)
            return []

        closed, new_mark = detect_new_closed_candles(
            raw, as_of=now, last_seen_close_time=self._last_seen_close_time
        )
        if not closed:
            return []
        self._last_seen_close_time = new_mark
        return closed

    def stop(self) -> None:
        self._stopped.set()

    async def run_forever(self, callback) -> None:
        """`callback(market, timeframe, candles)` is awaited once per poll
        that produced new closed candles. Runs until `stop()` is called."""
        while not self._stopped.is_set():
            candles = await self.poll_once()
            if candles:
                try:
                    await callback(self.market, self.timeframe, candles)
                except Exception:  # noqa: BLE001 - one bad callback must not kill the poller
                    logger.warning(
                        "market_poller_callback_failed",
                        extra={"market": self.market},
                        exc_info=True,
                    )
            try:
                await asyncio.wait_for(self._stopped.wait(), timeout=self._poll_interval)
            except TimeoutError:
                pass
