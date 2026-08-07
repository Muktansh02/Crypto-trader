"""Market-data freshness / health models.

Consumed today only by the read-only dashboard. Any future strategy/execution
code MUST check `DataQuality.is_fresh` (or equivalent) before treating data as
live — never assume a cached value is current. See ARCHITECTURE.md §6 and the
Phase 4 task spec §"Market Data Freshness".
"""

from __future__ import annotations

import datetime as dt
from enum import Enum

from pydantic import BaseModel, ConfigDict


class DataQuality(str, Enum):
    LIVE = "live"
    STALE = "stale"
    UNKNOWN = "unknown"
    INVALID = "invalid"


class StreamHealth(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exchange: str
    symbol: str
    stream: str  # "ticker" | "candles" | "orderbook" | "trades"
    last_update_at: dt.datetime | None = None
    quality: DataQuality = DataQuality.UNKNOWN
    connected: bool = False

    @property
    def age_seconds(self) -> float | None:
        if self.last_update_at is None:
            return None
        now = dt.datetime.now(dt.UTC)
        return max(0.0, (now - self.last_update_at).total_seconds())

    def with_staleness(self, stale_after_seconds: float) -> StreamHealth:
        if self.last_update_at is None:
            quality = DataQuality.UNKNOWN
        elif (self.age_seconds or 0) > stale_after_seconds:
            quality = DataQuality.STALE
        else:
            quality = DataQuality.LIVE
        return self.model_copy(update={"quality": quality})
