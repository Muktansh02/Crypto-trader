"""Translates the exchange-adapter-facing `app.domain.market.Candle`
(what `app.exchanges`/`app.db.repository.get_candles` produce) into the
Strategy Engine's look-ahead-safe `app.strategies.market_types` types.

This is the one deliberate seam between the two independently-built market
data representations — see `DECISIONS.md` ADR-024. Both the Forecasting
layer and (in the future) the Decision Pipeline should reuse this rather
than each growing their own conversion.
"""

from __future__ import annotations

from datetime import datetime

from app.domain.market import Candle as DomainCandle
from app.domain.market import CandleInterval
from app.strategies.market_types import Candle as StrategyCandle
from app.strategies.market_types import MarketDataWindow, Timeframe

_INTERVAL_TO_TIMEFRAME: dict[CandleInterval, Timeframe] = {
    CandleInterval.ONE_MINUTE: Timeframe.M1,
    CandleInterval.FIVE_MINUTES: Timeframe.M5,
    CandleInterval.FIFTEEN_MINUTES: Timeframe.M15,
    CandleInterval.ONE_HOUR: Timeframe.H1,
    CandleInterval.FOUR_HOURS: Timeframe.H4,
    CandleInterval.ONE_DAY: Timeframe.D1,
}


class UnsupportedIntervalError(Exception):
    """Raised when a `CandleInterval` has no equivalent `Timeframe` — the
    Strategy Engine (and therefore the forecasting layer built on top of
    its types) only supports the timeframes in `Timeframe`."""


def interval_to_timeframe(interval: CandleInterval) -> Timeframe:
    try:
        return _INTERVAL_TO_TIMEFRAME[interval]
    except KeyError as exc:
        raise UnsupportedIntervalError(
            f"{interval.value} has no Strategy Engine Timeframe equivalent; "
            f"supported: {[tf.value for tf in Timeframe]}"
        ) from exc


def to_strategy_candle(candle: DomainCandle) -> StrategyCandle:
    """Convert one domain `Candle` (Decimal-typed, exchange-adapter shape)
    to the Strategy Engine's `Candle` (float-typed). `close_time` is
    required by the Strategy Engine type but optional on the domain type —
    derive it from `interval` when the source didn't supply one."""
    timeframe = interval_to_timeframe(candle.interval)
    close_time = candle.close_time
    if close_time is None:
        from app.domain.market import interval_to_timedelta

        close_time = candle.open_time + interval_to_timedelta(candle.interval)
    return StrategyCandle(
        market=candle.symbol,
        timeframe=timeframe,
        open_time=candle.open_time,
        close_time=close_time,
        open=float(candle.open),
        high=float(candle.high),
        low=float(candle.low),
        close=float(candle.close),
        volume=float(candle.volume),
    )


def to_market_data_window(
    candles: list[DomainCandle], *, as_of: datetime | None = None
) -> MarketDataWindow:
    """Build a look-ahead-safe `MarketDataWindow` from ascending domain
    candles. `as_of` defaults to the last candle's `close_time` (i.e. "we
    know exactly as much as the most recent closed candle tells us") —
    pass an explicit `as_of` when simulating a specific historical instant
    that may be earlier than the last supplied candle's close (the
    caller — e.g. a backtest walk — is then responsible for having already
    excluded candles closing after that instant; `MarketDataWindow`
    construction itself re-verifies this and raises if violated).

    Raises `UnsupportedIntervalError` if any candle's interval has no
    `Timeframe` equivalent, or `ValueError` (via `MarketDataWindow`/
    pydantic validation) for empty input, mixed markets/timeframes,
    non-monotonic timestamps, or any candle closing after `as_of`.
    """
    if not candles:
        raise ValueError("candles must not be empty")
    strategy_candles = [to_strategy_candle(c) for c in candles]
    market = strategy_candles[0].market
    timeframe = strategy_candles[0].timeframe
    resolved_as_of = as_of if as_of is not None else strategy_candles[-1].close_time
    return MarketDataWindow(
        market=market,
        timeframe=timeframe,
        as_of=resolved_as_of,
        candles=tuple(strategy_candles),
    )
