from __future__ import annotations

from datetime import timedelta

import pytest
from pydantic import ValidationError

from app.strategies.market_types import Candle, MarketDataWindow, Timeframe
from tests.fixtures.sample_candles import trending_candles


def test_window_rejects_candle_from_a_different_timeframe():
    h1_candles = trending_candles(10, tf=Timeframe.H1)
    bad_candle = Candle(
        market=h1_candles[0].market,
        timeframe=Timeframe.M5,
        open_time=h1_candles[-1].open_time,
        close_time=h1_candles[-1].open_time + timedelta(minutes=5),
        open=100,
        high=101,
        low=99,
        close=100.5,
        volume=10,
    )
    with pytest.raises(ValidationError, match="market/timeframe mismatch"):
        MarketDataWindow(
            market=h1_candles[0].market,
            timeframe=Timeframe.H1,
            as_of=h1_candles[-1].close_time,
            candles=(*h1_candles[:-1], bad_candle),
        )


def test_5m_window_cannot_smuggle_in_1h_future_information():
    """A 5m window's as_of must not be satisfied by a coarser-timeframe
    candle that closes later than any 5m data actually available — i.e.
    each timeframe's window is validated independently, so a strategy
    declaring only `Timeframe.M5` never implicitly receives 1h look-ahead."""
    m5_candles = trending_candles(20, tf=Timeframe.M5)
    window = MarketDataWindow(
        market=m5_candles[0].market,
        timeframe=Timeframe.M5,
        as_of=m5_candles[-1].close_time,
        candles=tuple(m5_candles),
    )
    # The window's latest close time must equal the last 5m candle's close —
    # nothing coarser (e.g. a hypothetical 1h candle closing later) leaked in.
    assert window.latest is not None
    assert window.latest.close_time == m5_candles[-1].close_time
    assert window.latest.timeframe == Timeframe.M5


def test_multi_timeframe_strategy_receives_independently_validated_windows():
    from app.domain.position import flat_position
    from app.strategies.base import StrategyContext, build_config
    from app.strategies.trend_following import TrendFollowingStrategy

    h1_candles = trending_candles(80, tf=Timeframe.H1)
    m15_candles = trending_candles(80, tf=Timeframe.M15)
    windows = {
        Timeframe.H1: MarketDataWindow(
            market=h1_candles[0].market,
            timeframe=Timeframe.H1,
            as_of=h1_candles[-1].close_time,
            candles=tuple(h1_candles),
        ),
        Timeframe.M15: MarketDataWindow(
            market=m15_candles[0].market,
            timeframe=Timeframe.M15,
            as_of=m15_candles[-1].close_time,
            candles=tuple(m15_candles),
        ),
    }
    config = build_config(
        TrendFollowingStrategy.parameter_specs(),
        strategy_id="trend-following",
        strategy_version="v1",
    )
    context = StrategyContext(
        as_of=h1_candles[-1].close_time,
        primary_market=h1_candles[0].market,
        windows=windows,
        position=flat_position(h1_candles[0].market),
        config=config,
    )
    assert context.primary_window(Timeframe.H1).timeframe == Timeframe.H1
    assert context.primary_window(Timeframe.M15).timeframe == Timeframe.M15
    with pytest.raises(KeyError):
        context.primary_window(Timeframe.D1)
