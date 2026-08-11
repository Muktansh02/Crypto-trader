"""Bridges `app.domain.market.Candle` (exchange/DB-shaped, `Decimal`,
`CandleInterval`) to `app.strategies.market_types.Candle` (Strategy Engine
-shaped, `float`, `Timeframe`) — the two independent `Candle` types this
trunk deliberately kept separate (`DECISIONS.md` ADR-024). This module is
the one translation seam; nothing else should convert between them.

Also enforces candle finalization: an exchange candle with no `close_time`
(both `CoinDCXProvider` and `MockExchangeProvider` may omit it) is only
treated as closed once its *computed* close time (`open_time` + interval
duration) has passed — an in-progress candle must never be handed to a
strategy as if it were final.
"""

from __future__ import annotations

import datetime as dt

from app.domain.market import Candle as ExchangeCandle
from app.domain.market import CandleInterval, interval_to_timedelta
from app.strategies.market_types import Candle as StrategyCandle
from app.strategies.market_types import Timeframe

_INTERVAL_TO_TIMEFRAME: dict[CandleInterval, Timeframe] = {
    CandleInterval.ONE_MINUTE: Timeframe.M1,
    CandleInterval.FIVE_MINUTES: Timeframe.M5,
    CandleInterval.FIFTEEN_MINUTES: Timeframe.M15,
    CandleInterval.ONE_HOUR: Timeframe.H1,
    CandleInterval.FOUR_HOURS: Timeframe.H4,
    CandleInterval.ONE_DAY: Timeframe.D1,
}


def timeframe_to_interval(timeframe: Timeframe) -> CandleInterval:
    for interval, tf in _INTERVAL_TO_TIMEFRAME.items():
        if tf is timeframe:
            return interval
    raise ValueError(f"no CandleInterval mapping for timeframe {timeframe!r}")


def _effective_close_time(candle: ExchangeCandle) -> dt.datetime:
    if candle.close_time is not None:
        return candle.close_time
    return candle.open_time + interval_to_timedelta(candle.interval)


def is_closed(candle: ExchangeCandle, *, as_of: dt.datetime) -> bool:
    """True only once the candle's close time has actually passed."""
    return _effective_close_time(candle) <= as_of


def to_strategy_candle(candle: ExchangeCandle) -> StrategyCandle:
    """Convert one already-closed exchange candle. Does not itself check
    `is_closed` — callers must filter first (see `closed_strategy_candles`)."""
    timeframe = _INTERVAL_TO_TIMEFRAME.get(candle.interval)
    if timeframe is None:
        raise ValueError(
            f"CandleInterval {candle.interval!r} has no Strategy Engine Timeframe "
            "equivalent — the Strategy Engine only supports 1m/5m/15m/1h/4h/1d"
        )
    return StrategyCandle(
        market=candle.symbol,
        timeframe=timeframe,
        open_time=candle.open_time,
        close_time=_effective_close_time(candle),
        open=float(candle.open),
        high=float(candle.high),
        low=float(candle.low),
        close=float(candle.close),
        volume=float(candle.volume),
    )


def closed_strategy_candles(
    candles: list[ExchangeCandle], *, as_of: dt.datetime
) -> list[StrategyCandle]:
    """Filter to closed candles only, convert, and sort by close time —
    the shape `MarketDataWindow`/strategies expect."""
    closed = [c for c in candles if is_closed(c, as_of=as_of)]
    converted = [to_strategy_candle(c) for c in closed]
    return sorted(converted, key=lambda c: c.close_time)
