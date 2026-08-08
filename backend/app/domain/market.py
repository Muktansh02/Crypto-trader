"""Canonical, exchange-neutral market data models.

Every exchange adapter (CoinDCX, and future adapters) must translate its
native payloads into these models before anything outside `exchanges/` sees
the data. Nothing here should ever contain CoinDCX-specific field names.

Money/quantity fields are `Decimal`, never `float` (DATABASE.md §2).
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


class MarketStatus(str, Enum):
    ACTIVE = "active"
    INACTIVE = "inactive"
    UNKNOWN = "unknown"


class CandleInterval(str, Enum):
    """Canonical candle intervals. Only intervals actually supported by the
    exchange's public candle API are exposed to callers — see
    exchanges/coindcx/constants.py::SUPPORTED_CANDLE_INTERVALS for the set
    CoinDCX documents today."""

    ONE_MINUTE = "1m"
    FIVE_MINUTES = "5m"
    FIFTEEN_MINUTES = "15m"
    THIRTY_MINUTES = "30m"
    ONE_HOUR = "1h"
    TWO_HOURS = "2h"
    FOUR_HOURS = "4h"
    SIX_HOURS = "6h"
    EIGHT_HOURS = "8h"
    TWELVE_HOURS = "12h"
    ONE_DAY = "1d"
    THREE_DAYS = "3d"
    ONE_WEEK = "1w"
    ONE_MONTH = "1M"


_INTERVAL_DURATIONS: dict[CandleInterval, dt.timedelta] = {
    CandleInterval.ONE_MINUTE: dt.timedelta(minutes=1),
    CandleInterval.FIVE_MINUTES: dt.timedelta(minutes=5),
    CandleInterval.FIFTEEN_MINUTES: dt.timedelta(minutes=15),
    CandleInterval.THIRTY_MINUTES: dt.timedelta(minutes=30),
    CandleInterval.ONE_HOUR: dt.timedelta(hours=1),
    CandleInterval.TWO_HOURS: dt.timedelta(hours=2),
    CandleInterval.FOUR_HOURS: dt.timedelta(hours=4),
    CandleInterval.SIX_HOURS: dt.timedelta(hours=6),
    CandleInterval.EIGHT_HOURS: dt.timedelta(hours=8),
    CandleInterval.TWELVE_HOURS: dt.timedelta(hours=12),
    CandleInterval.ONE_DAY: dt.timedelta(days=1),
    CandleInterval.THREE_DAYS: dt.timedelta(days=3),
    CandleInterval.ONE_WEEK: dt.timedelta(weeks=1),
    CandleInterval.ONE_MONTH: dt.timedelta(days=30),
}


def interval_to_timedelta(interval: CandleInterval) -> dt.timedelta:
    return _INTERVAL_DURATIONS[interval]


class CanonicalModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Market(CanonicalModel):
    exchange: str
    symbol: str  # canonical internal symbol, e.g. "BTC-USDT"
    exchange_symbol: str  # native exchange identifier, e.g. "B-BTC_USDT"
    base_currency: str
    target_currency: str
    min_quantity: Decimal | None = None
    max_quantity: Decimal | None = None
    min_notional: Decimal | None = None
    price_precision: int | None = None
    quantity_precision: int | None = None
    step_size: Decimal | None = None
    order_types: list[str] = Field(default_factory=list)
    status: MarketStatus = MarketStatus.UNKNOWN
    extra: dict = Field(default_factory=dict)

    @field_validator("min_quantity", "max_quantity", "min_notional", "step_size")
    @classmethod
    def _non_negative(cls, v: Decimal | None) -> Decimal | None:
        if v is not None and v < 0:
            raise ValueError("must be non-negative")
        return v


class Ticker(CanonicalModel):
    exchange: str
    symbol: str
    last_price: Decimal
    bid: Decimal | None = None
    ask: Decimal | None = None
    high_24h: Decimal | None = None
    low_24h: Decimal | None = None
    volume_24h: Decimal | None = None
    change_24h_pct: Decimal | None = None
    timestamp: dt.datetime

    @field_validator("last_price")
    @classmethod
    def _price_positive(cls, v: Decimal) -> Decimal:
        if v <= 0:
            raise ValueError("last_price must be positive")
        return v

    @field_validator("timestamp")
    @classmethod
    def _tz_aware_utc(cls, v: dt.datetime) -> dt.datetime:
        if v.tzinfo is None:
            return v.replace(tzinfo=dt.UTC)
        return v.astimezone(dt.UTC)


class Candle(CanonicalModel):
    exchange: str
    symbol: str
    interval: CandleInterval
    open_time: dt.datetime
    close_time: dt.datetime | None = None
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal = Decimal(0)

    @field_validator("open_time", "close_time")
    @classmethod
    def _tz_aware(cls, v: dt.datetime | None) -> dt.datetime | None:
        if v is None:
            return None
        if v.tzinfo is None:
            return v.replace(tzinfo=dt.UTC)
        return v.astimezone(dt.UTC)

    @field_validator("open", "high", "low", "close")
    @classmethod
    def _positive(cls, v: Decimal) -> Decimal:
        if v <= 0:
            raise ValueError("OHLC values must be positive")
        return v

    @field_validator("volume")
    @classmethod
    def _volume_non_negative(cls, v: Decimal) -> Decimal:
        if v < 0:
            raise ValueError("volume must be non-negative")
        return v

    @model_validator(mode="after")
    def _ohlc_relationship_is_possible(self) -> Candle:
        if self.high < self.low:
            raise ValueError("high must be >= low")
        if self.high < self.open or self.high < self.close:
            raise ValueError("high must be >= open and close")
        if self.low > self.open or self.low > self.close:
            raise ValueError("low must be <= open and close")
        return self


class TradeSide(str, Enum):
    BUY = "buy"
    SELL = "sell"
    UNKNOWN = "unknown"


class Trade(CanonicalModel):
    exchange: str
    symbol: str
    trade_id: str
    price: Decimal
    quantity: Decimal
    side: TradeSide = TradeSide.UNKNOWN
    timestamp: dt.datetime

    @field_validator("price", "quantity")
    @classmethod
    def _positive(cls, v: Decimal) -> Decimal:
        if v <= 0:
            raise ValueError("price and quantity must be positive")
        return v

    @field_validator("timestamp")
    @classmethod
    def _tz_aware(cls, v: dt.datetime) -> dt.datetime:
        if v.tzinfo is None:
            return v.replace(tzinfo=dt.UTC)
        return v.astimezone(dt.UTC)


class OrderBookLevel(CanonicalModel):
    price: Decimal
    quantity: Decimal

    @field_validator("price", "quantity")
    @classmethod
    def _non_negative(cls, v: Decimal) -> Decimal:
        if v < 0:
            raise ValueError("orderbook level price/quantity must be non-negative")
        return v


class OrderBook(CanonicalModel):
    exchange: str
    symbol: str
    bids: list[OrderBookLevel]
    asks: list[OrderBookLevel]
    timestamp: dt.datetime
    sequence: int | None = None
    is_snapshot: bool = True

    @field_validator("timestamp")
    @classmethod
    def _tz_aware(cls, v: dt.datetime) -> dt.datetime:
        if v.tzinfo is None:
            return v.replace(tzinfo=dt.UTC)
        return v.astimezone(dt.UTC)

    @model_validator(mode="after")
    def _book_is_crossed_check(self) -> OrderBook:
        # A crossed book (best bid >= best ask) is a data-quality signal, not a
        # hard rejection here (transient crosses can happen mid-update); callers
        # (OrderBookStateManager) decide whether to quarantine.
        return self
