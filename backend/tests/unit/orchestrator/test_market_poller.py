from __future__ import annotations

import datetime as dt
from decimal import Decimal

from app.domain.market import Candle as ExchangeCandle
from app.domain.market import CandleInterval
from app.orchestrator.market_poller import detect_new_closed_candles

EPOCH = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)


def _candle(i: int, *, close_time: dt.datetime | None = None) -> ExchangeCandle:
    open_time = EPOCH + dt.timedelta(hours=i)
    price = Decimal(100 + i)
    return ExchangeCandle(
        exchange="mock",
        symbol="BTC-USDT",
        interval=CandleInterval.ONE_HOUR,
        open_time=open_time,
        close_time=close_time if close_time is not None else open_time + dt.timedelta(hours=1),
        open=price,
        high=price + 2,
        low=price - 2,
        close=price + 1,
        volume=Decimal(10),
    )


def test_first_poll_returns_all_closed_candles():
    candles = [_candle(i) for i in range(5)]
    as_of = candles[-1].close_time
    closed, mark = detect_new_closed_candles(candles, as_of=as_of, last_seen_close_time=None)
    assert len(closed) == 5
    assert mark == as_of


def test_second_poll_with_no_new_candles_returns_nothing():
    candles = [_candle(i) for i in range(5)]
    as_of = candles[-1].close_time
    _, mark = detect_new_closed_candles(candles, as_of=as_of, last_seen_close_time=None)
    closed_again, mark_again = detect_new_closed_candles(
        candles, as_of=as_of, last_seen_close_time=mark
    )
    assert closed_again == []
    assert mark_again == mark


def test_in_progress_candle_is_never_returned():
    candles = [_candle(i) for i in range(3)]
    # The 4th candle hasn't closed yet relative to `as_of`.
    in_progress = _candle(3, close_time=EPOCH + dt.timedelta(hours=10))
    all_candles = [*candles, in_progress]
    as_of = candles[-1].close_time  # before in_progress's close_time
    closed, mark = detect_new_closed_candles(all_candles, as_of=as_of, last_seen_close_time=None)
    assert len(closed) == 3
    assert mark == candles[-1].close_time


def test_new_candle_after_first_poll_is_detected_once():
    initial = [_candle(i) for i in range(3)]
    _, mark = detect_new_closed_candles(
        initial, as_of=initial[-1].close_time, last_seen_close_time=None
    )

    extended = [*initial, _candle(3)]
    closed, new_mark = detect_new_closed_candles(
        extended, as_of=extended[-1].close_time, last_seen_close_time=mark
    )
    # The full window is returned (strategies need history for warm-up), not
    # just the delta — the *dedup* signal is the advancing high-water mark.
    assert len(closed) == 4
    assert closed[-1].close_time == extended[-1].close_time
    assert new_mark == extended[-1].close_time

    # Polling again with the same data must not re-detect the same candle.
    closed_again, _ = detect_new_closed_candles(
        extended, as_of=extended[-1].close_time, last_seen_close_time=new_mark
    )
    assert closed_again == []


def test_empty_candle_list_returns_unchanged_mark():
    closed, mark = detect_new_closed_candles([], as_of=EPOCH, last_seen_close_time=EPOCH)
    assert closed == []
    assert mark == EPOCH
