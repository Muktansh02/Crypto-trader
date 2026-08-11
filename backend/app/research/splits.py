"""Chronological data splitting and walk-forward window generation (task
spec §"Temporal Data Splitting"/"Walk-Forward Testing").

Hard rule enforced throughout this package: **no random shuffling of
time-series data**. Every split/window below is a contiguous slice of an
ascending-by-`open_time` candle list. `app.strategies.market_types.Candle`'s
own `MarketDataWindow` validator independently re-enforces "no candle after
`as_of`" at the point of use (`pipeline.py`), so even a bug here cannot
silently leak future data into a signal.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from app.domain.market import Candle
from app.research.config import WindowType


class NonChronologicalDataError(ValueError):
    """Raised when candles are not strictly ascending by `open_time` —
    refuses to silently sort, since silent reordering could mask an upstream
    data bug (task spec §"No Random Shuffling" / "Data Gap Handling":
    surface problems, don't paper over them)."""


def assert_chronological(candles: list[Candle]) -> None:
    for prev, cur in zip(candles, candles[1:], strict=False):
        if cur.open_time <= prev.open_time:
            raise NonChronologicalDataError(
                f"candles not strictly ascending: {prev.open_time} -> {cur.open_time}"
            )


@dataclass(frozen=True)
class TemporalSplit:
    """TRAIN/DEVELOPMENT -> VALIDATION -> OUT-OF-SAMPLE TEST -> FORWARD TEST,
    per task spec §"Temporal Data Splitting". `forward` is typically empty
    for a pure historical backtest (there is no live forward-testing feed to
    draw on yet — see `drift.py` for how this package stands in for it)."""

    train: list[Candle]
    validation: list[Candle]
    test: list[Candle]
    forward: list[Candle]


def chronological_split(
    candles: list[Candle],
    *,
    train_frac: float = 0.6,
    validation_frac: float = 0.2,
    test_frac: float = 0.2,
) -> TemporalSplit:
    """Split candles into contiguous, chronologically-ordered TRAIN /
    VALIDATION / TEST segments (fractions must sum to 1.0). Never shuffles;
    never samples out of order."""
    if abs((train_frac + validation_frac + test_frac) - 1.0) > 1e-9:
        raise ValueError("train_frac + validation_frac + test_frac must sum to 1.0")
    assert_chronological(candles)
    n = len(candles)
    train_end = int(n * train_frac)
    val_end = train_end + int(n * validation_frac)
    return TemporalSplit(
        train=candles[:train_end],
        validation=candles[train_end:val_end],
        test=candles[val_end:],
        forward=[],
    )


@dataclass(frozen=True)
class WalkForwardWindow:
    index: int
    train: list[Candle]
    test: list[Candle]
    train_start: dt.datetime
    train_end: dt.datetime
    test_start: dt.datetime
    test_end: dt.datetime


def generate_walk_forward_windows(
    candles: list[Candle],
    *,
    window_type: WindowType,
    train_period_days: int,
    test_period_days: int,
    step_days: int,
) -> list[WalkForwardWindow]:
    """Slide a train/test window across chronologically-ordered candles.

    EXPANDING: the train window always starts at the beginning of the
    series and grows; ROLLING: the train window is a fixed-length segment
    that slides forward with the test window. Both only ever look backward
    from the test window's start — this is the walk-forward guarantee that
    strategy parameters selected on `train` are validated on genuinely
    unseen `test` data (task spec §"Walk-Forward Testing"/"Purpose":
    "helps determine whether performance survives changing market
    regimes")."""
    assert_chronological(candles)
    if not candles:
        return []

    train_delta = dt.timedelta(days=train_period_days)
    test_delta = dt.timedelta(days=test_period_days)
    step_delta = dt.timedelta(days=step_days)

    series_start = candles[0].open_time
    series_end = candles[-1].open_time

    windows: list[WalkForwardWindow] = []
    index = 0
    test_start = series_start + train_delta
    while test_start + test_delta <= series_end + step_delta:
        test_end = min(test_start + test_delta, series_end + dt.timedelta(seconds=1))
        train_start = (
            series_start if window_type == WindowType.EXPANDING else test_start - train_delta
        )

        train_slice = [c for c in candles if train_start <= c.open_time < test_start]
        test_slice = [c for c in candles if test_start <= c.open_time < test_end]

        if train_slice and test_slice:
            windows.append(
                WalkForwardWindow(
                    index=index,
                    train=train_slice,
                    test=test_slice,
                    train_start=train_slice[0].open_time,
                    train_end=train_slice[-1].open_time,
                    test_start=test_slice[0].open_time,
                    test_end=test_slice[-1].open_time,
                )
            )
            index += 1

        test_start += step_delta
        if test_start > series_end:
            break

    return windows
