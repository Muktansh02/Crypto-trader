"""Market-data freshness check (task spec "DATA FRESHNESS": "Every decision
must verify that market data is fresh. If stale: NO NEW TRADE. Record:
STALE_MARKET_DATA."). A pure function — no I/O — so it's trivially unit
-testable; the caller (`runner.py`) supplies the last observed candle close
time and the current wall clock."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass


@dataclass(frozen=True)
class FreshnessCheck:
    is_fresh: bool
    age_seconds: float
    max_staleness_seconds: float


def check_freshness(
    *, last_observation_at: dt.datetime | None, now: dt.datetime, max_staleness_seconds: float
) -> FreshnessCheck:
    if last_observation_at is None:
        return FreshnessCheck(
            is_fresh=False, age_seconds=float("inf"), max_staleness_seconds=max_staleness_seconds
        )
    age = (now - last_observation_at).total_seconds()
    return FreshnessCheck(
        is_fresh=0 <= age <= max_staleness_seconds,
        age_seconds=age,
        max_staleness_seconds=max_staleness_seconds,
    )
