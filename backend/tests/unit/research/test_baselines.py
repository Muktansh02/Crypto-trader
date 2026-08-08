from __future__ import annotations

import datetime as dt
from decimal import Decimal

from app.domain.market import Candle, CandleInterval
from app.domain.position import flat_position
from app.domain.signal import SignalAction
from app.forecasting.market_data_adapter import to_market_data_window
from app.research.baselines import BuyAndHoldStrategy, NoTradeStrategy
from app.strategies.base import StrategyContext, build_config
from app.strategies.market_types import Timeframe


def make_domain_candles(n: int) -> list[Candle]:
    start = dt.datetime(2025, 1, 1, tzinfo=dt.UTC)
    candles = []
    for i in range(n):
        p = Decimal(100 + i)
        candles.append(
            Candle(
                exchange="coindcx",
                symbol="BTC-USDT",
                interval=CandleInterval.ONE_HOUR,
                open_time=start + dt.timedelta(hours=i),
                open=p,
                high=p + 1,
                low=p,
                close=p,
                volume=Decimal(10),
            )
        )
    return candles


def make_context(strategy, candles) -> StrategyContext:
    window = to_market_data_window(candles)
    return StrategyContext(
        as_of=window.as_of,
        primary_market="BTC-USDT",
        windows={Timeframe.H1: window},
        position=flat_position("BTC-USDT"),
        config=strategy.config,
    )


class TestBuyAndHoldStrategy:
    def test_buys_when_flat_then_holds_forever(self):
        strategy_cls = BuyAndHoldStrategy
        config = build_config(
            strategy_cls.parameter_specs(),
            strategy_id=strategy_cls.STRATEGY_ID,
            strategy_version="v1",
        )
        strategy = strategy_cls(config)
        strategy.initialize()

        candles = make_domain_candles(3)
        context = make_context(strategy, candles)
        features = strategy.calculate_features(to_market_data_window(candles))
        signal = strategy.generate_signal(context, features)
        assert signal.action == SignalAction.BUY


class TestNoTradeStrategy:
    def test_always_holds(self):
        strategy_cls = NoTradeStrategy
        config = build_config(
            strategy_cls.parameter_specs(),
            strategy_id=strategy_cls.STRATEGY_ID,
            strategy_version="v1",
        )
        strategy = strategy_cls(config)
        strategy.initialize()

        candles = make_domain_candles(3)
        context = make_context(strategy, candles)
        features = strategy.calculate_features(to_market_data_window(candles))
        signal = strategy.generate_signal(context, features)
        assert signal.action == SignalAction.HOLD
