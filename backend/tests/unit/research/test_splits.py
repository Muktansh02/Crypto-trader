from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest

from app.domain.market import Candle, CandleInterval
from app.research.config import WindowType
from app.research.splits import (
    NonChronologicalDataError,
    assert_chronological,
    chronological_split,
    generate_walk_forward_windows,
)


def make_daily_candles(n: int) -> list[Candle]:
    start = dt.datetime(2025, 1, 1, tzinfo=dt.UTC)
    candles = []
    for i in range(n):
        p = Decimal(100 + i)
        candles.append(
            Candle(
                exchange="coindcx",
                symbol="BTC-USDT",
                interval=CandleInterval.ONE_DAY,
                open_time=start + dt.timedelta(days=i),
                open=p,
                high=p + 1,
                low=p,
                close=p,
                volume=Decimal(1),
            )
        )
    return candles


class TestChronologicalSplit:
    def test_split_is_contiguous_and_never_shuffled(self):
        candles = make_daily_candles(100)
        split = chronological_split(candles, train_frac=0.6, validation_frac=0.2, test_frac=0.2)
        assert len(split.train) == 60
        assert len(split.validation) == 20
        assert len(split.test) == 20
        assert split.train + split.validation + split.test == candles

    def test_rejects_fractions_not_summing_to_one(self):
        candles = make_daily_candles(10)
        with pytest.raises(ValueError):
            chronological_split(candles, train_frac=0.5, validation_frac=0.5, test_frac=0.5)

    def test_assert_chronological_rejects_out_of_order_candles(self):
        candles = make_daily_candles(5)
        reversed_candles = list(reversed(candles))
        with pytest.raises(NonChronologicalDataError):
            assert_chronological(reversed_candles)


class TestWalkForwardWindows:
    def test_expanding_window_train_always_starts_at_series_start(self):
        candles = make_daily_candles(200)
        windows = generate_walk_forward_windows(
            candles,
            window_type=WindowType.EXPANDING,
            train_period_days=60,
            test_period_days=30,
            step_days=30,
        )
        assert len(windows) >= 2
        for w in windows:
            assert w.train[0].open_time == candles[0].open_time
            assert w.train_end < w.test_start

    def test_rolling_window_train_length_is_bounded(self):
        candles = make_daily_candles(200)
        windows = generate_walk_forward_windows(
            candles,
            window_type=WindowType.ROLLING,
            train_period_days=60,
            test_period_days=30,
            step_days=30,
        )
        assert len(windows) >= 2
        for w in windows:
            span_days = (w.train[-1].open_time - w.train[0].open_time).days
            assert span_days <= 60

    def test_windows_never_look_beyond_test_end(self):
        candles = make_daily_candles(150)
        windows = generate_walk_forward_windows(
            candles,
            window_type=WindowType.EXPANDING,
            train_period_days=30,
            test_period_days=15,
            step_days=15,
        )
        for w in windows:
            assert all(c.open_time < w.test_start for c in w.train)
            assert all(c.open_time >= w.test_start for c in w.test)
