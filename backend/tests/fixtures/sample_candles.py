"""Deterministic synthetic OHLCV generators for tests.

No external data files or network calls — every fixture is a pure function
of its seed/parameters so tests are fully reproducible (see
test_determinism.py).
"""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta

from app.strategies.market_types import Candle, MarketDataWindow, Timeframe

EPOCH = datetime(2024, 1, 1, tzinfo=UTC)


def _candle(
    market: str,
    tf: Timeframe,
    open_time: datetime,
    o: float,
    h: float,
    lo: float,
    c: float,
    v: float,
) -> Candle:
    return Candle(
        market=market,
        timeframe=tf,
        open_time=open_time,
        close_time=open_time + timedelta(seconds=tf.seconds),
        open=o,
        high=h,
        low=lo,
        close=c,
        volume=v,
    )


def flat_candles(
    n: int,
    *,
    market: str = "BTCINR",
    tf: Timeframe = Timeframe.H1,
    price: float = 100.0,
    volume: float = 10.0,
) -> list[Candle]:
    """A perfectly flat, low-volatility series — useful for warm-up/NOT_READY tests."""
    out = []
    t = EPOCH
    for _ in range(n):
        out.append(_candle(market, tf, t, price, price * 1.0005, price * 0.9995, price, volume))
        t += timedelta(seconds=tf.seconds)
    return out


def trending_candles(
    n: int,
    *,
    market: str = "BTCINR",
    tf: Timeframe = Timeframe.H1,
    start_price: float = 100.0,
    drift_pct: float = 0.5,
    volume: float = 20.0,
    seed: int = 42,
) -> list[Candle]:
    """A steadily trending series (drift_pct per bar) with mild deterministic noise."""
    rng = random.Random(seed)
    out = []
    t = EPOCH
    price = start_price
    for _ in range(n):
        noise = rng.uniform(-0.1, 0.1)
        open_p = price
        close_p = price * (1 + (drift_pct + noise) / 100)
        high_p = max(open_p, close_p) * 1.002
        low_p = min(open_p, close_p) * 0.998
        vol = volume * (1 + rng.uniform(-0.2, 0.2))
        out.append(_candle(market, tf, t, open_p, high_p, low_p, close_p, vol))
        price = close_p
        t += timedelta(seconds=tf.seconds)
    return out


def sideways_candles(
    n: int,
    *,
    market: str = "BTCINR",
    tf: Timeframe = Timeframe.H1,
    center: float = 100.0,
    amplitude_pct: float = 1.5,
    volume: float = 15.0,
    seed: int = 7,
) -> list[Candle]:
    """A mean-reverting, range-bound series oscillating around `center`."""
    import math

    rng = random.Random(seed)
    out = []
    t = EPOCH
    for i in range(n):
        cycle = math.sin(i / 6.0) * amplitude_pct / 100
        noise = rng.uniform(-0.002, 0.002)
        open_p = center * (1 + cycle + noise)
        close_p = center * (1 + math.sin((i + 1) / 6.0) * amplitude_pct / 100 + noise)
        high_p = max(open_p, close_p) * 1.001
        low_p = min(open_p, close_p) * 0.999
        vol = volume * (1 + rng.uniform(-0.15, 0.15))
        out.append(_candle(market, tf, t, open_p, high_p, low_p, close_p, vol))
        t += timedelta(seconds=tf.seconds)
    return out


def breakout_candles(
    n_range: int,
    *,
    market: str = "BTCINR",
    tf: Timeframe = Timeframe.H1,
    range_low: float = 95.0,
    range_high: float = 105.0,
    volume: float = 10.0,
    seed: int = 3,
) -> list[Candle]:
    """`n_range` bars of tight consolidation followed by a sharp volume-backed
    breakout above `range_high`."""
    rng = random.Random(seed)
    out = []
    t = EPOCH
    for _ in range(n_range):
        mid = (range_low + range_high) / 2
        jitter = rng.uniform(-1, 1)
        open_p = mid + jitter
        close_p = mid + rng.uniform(-1, 1)
        high_p = max(open_p, close_p, mid) + rng.uniform(0, 1)
        low_p = min(open_p, close_p, mid) - rng.uniform(0, 1)
        vol = volume * (1 + rng.uniform(-0.1, 0.1))
        out.append(
            _candle(
                market, tf, t, open_p, min(high_p, range_high), max(low_p, range_low), close_p, vol
            )
        )
        t += timedelta(seconds=tf.seconds)

    for step in range(1, 15):
        open_p = range_high + (step - 1) * 1.5
        close_p = range_high + step * 1.5
        high_p = close_p * 1.005
        low_p = open_p * 0.998
        vol = volume * (2.5 + step * 0.2)
        out.append(_candle(market, tf, t, open_p, high_p, low_p, close_p, vol))
        t += timedelta(seconds=tf.seconds)
    return out


def window_from(candles: list[Candle], *, up_to: int | None = None) -> MarketDataWindow:
    """Build a causal MarketDataWindow from the first `up_to` candles (or all)."""
    sliced = candles if up_to is None else candles[:up_to]
    market = sliced[0].market
    tf = sliced[0].timeframe
    return MarketDataWindow(
        market=market, timeframe=tf, as_of=sliced[-1].close_time, candles=tuple(sliced)
    )
