"""Exchange-neutral market data models shared by the Strategy Engine.

These mirror the shapes described in ARCHITECTURE.md §5/§6 (`Candle`, `Ticker`)
but are scoped here to what the Phase 6 Strategy & Signal Intelligence Engine
needs. When Phase 2 (Exchange Integration Layer) lands, exchange adapters must
normalize into these same models rather than introducing parallel ones.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import Enum

from pydantic import BaseModel, Field, model_validator


class Timeframe(str, Enum):
    """Supported candle timeframes for multi-timeframe analysis."""

    M1 = "1m"
    M5 = "5m"
    M15 = "15m"
    H1 = "1h"
    H4 = "4h"
    D1 = "1d"

    @property
    def seconds(self) -> int:
        return {
            Timeframe.M1: 60,
            Timeframe.M5: 5 * 60,
            Timeframe.M15: 15 * 60,
            Timeframe.H1: 60 * 60,
            Timeframe.H4: 4 * 60 * 60,
            Timeframe.D1: 24 * 60 * 60,
        }[self]


class Candle(BaseModel):
    """A single OHLCV candle, closed at `close_time`.

    `close_time` is the authoritative timestamp for look-ahead protection:
    a candle's data must not be considered "available" until its close time
    has passed relative to the strategy clock.
    """

    model_config = {"frozen": True}

    market: str
    timeframe: Timeframe
    open_time: datetime
    close_time: datetime
    open: float = Field(gt=0)
    high: float = Field(gt=0)
    low: float = Field(gt=0)
    close: float = Field(gt=0)
    volume: float = Field(ge=0)

    @model_validator(mode="after")
    def _validate_ohlc(self) -> Candle:
        if self.high < max(self.open, self.close, self.low):
            raise ValueError("high must be >= open, close, low")
        if self.low > min(self.open, self.close, self.high):
            raise ValueError("low must be <= open, close, high")
        if self.close_time <= self.open_time:
            raise ValueError("close_time must be after open_time")
        return self

    @property
    def is_bullish(self) -> bool:
        return self.close >= self.open


class MarketDataWindow(BaseModel):
    """An ordered, immutable window of candles for one market/timeframe.

    Strategies receive this instead of raw exchange data. The window is the
    strategy's *entire* view of history up to `as_of` — nothing after `as_of`
    is present, which is what makes look-ahead structurally impossible rather
    than merely discouraged.
    """

    model_config = {"frozen": True}

    market: str
    timeframe: Timeframe
    as_of: datetime
    candles: tuple[Candle, ...]

    @model_validator(mode="after")
    def _validate_window(self) -> MarketDataWindow:
        for c in self.candles:
            if c.market != self.market or c.timeframe != self.timeframe:
                raise ValueError("candle market/timeframe mismatch with window")
            if c.close_time > self.as_of:
                raise ValueError(
                    f"look-ahead violation: candle close_time {c.close_time} "
                    f"is after window as_of {self.as_of}"
                )
        for prev, cur in zip(self.candles, self.candles[1:], strict=False):
            if cur.open_time <= prev.open_time:
                raise ValueError("candles must be strictly increasing in open_time")
        return self

    @property
    def latest(self) -> Candle | None:
        return self.candles[-1] if self.candles else None

    def is_fresh(self, max_staleness_seconds: float) -> bool:
        """Whether the newest candle's close_time is recent enough vs. as_of."""
        if self.latest is None:
            return False
        age = (self.as_of - self.latest.close_time).total_seconds()
        return 0 <= age <= max_staleness_seconds


def utcnow() -> datetime:
    return datetime.now(UTC)
