"""Comparison baseline strategies (task spec §"Baseline Systems").

Every experiment must be compared against at least: buy-and-hold, no-trade,
naive momentum, a simple moving-average strategy, and a naive forecast. All
five are implemented as ordinary `IStrategy`s so they run through the
*identical* pipeline/execution/fee/slippage machinery real strategies do
(no special-cased "baseline mode" in the backtest engine) — the fairest
possible comparison. `NaiveForecastStrategy` reuses
`app.forecasting.baselines.drift` directly rather than reimplementing it.
"""

from __future__ import annotations

from app.domain.signal import MarketRegime, Signal, SignalAction, SignalStrength, hold_signal
from app.strategies.base import IStrategy, ParameterSpec, ParameterType, StrategyContext
from app.strategies.features import indicators as ind
from app.strategies.features.pipeline import FeatureSet
from app.strategies.market_types import Timeframe


class BuyAndHoldStrategy(IStrategy):
    """BUY once (on the first bar it is flat), then never trade again."""

    STRATEGY_ID = "baseline-buy-and-hold"
    required_timeframes = (Timeframe.H1,)
    min_history_candles = 1

    @property
    def strategy_id(self) -> str:
        return self.STRATEGY_ID

    @property
    def strategy_version(self) -> str:
        return "v1"

    @classmethod
    def parameter_specs(cls) -> list[ParameterSpec]:
        return []

    def generate_signal(self, context: StrategyContext, features: FeatureSet) -> Signal:
        market, ts, tf = context.primary_market, context.as_of, self.required_timeframes[0]
        data_ts = features.candles[-1].close_time
        if context.position.is_flat and context.position.can_buy():
            close = features.close[-1]
            return Signal(
                timestamp=ts,
                market=market,
                timeframe=tf,
                strategy_id=self.strategy_id,
                strategy_version=self.strategy_version,
                action=SignalAction.BUY,
                strength=SignalStrength(strength=1.0, model_confidence=1.0),
                entry_zone=(close * 0.999, close * 1.001),
                regime=MarketRegime.UNKNOWN,
                reason="baseline: buy once and hold for the remainder of the period",
                data_timestamp=data_ts,
            )
        return hold_signal(
            timestamp=ts,
            market=market,
            timeframe=tf,
            strategy_id=self.strategy_id,
            strategy_version=self.strategy_version,
            reason="already holding — buy-and-hold never sells",
            data_timestamp=data_ts,
        )


class NoTradeStrategy(IStrategy):
    """Always HOLD. The floor every other variant must beat net of fees —
    a system that can't beat cash sitting still has no edge."""

    STRATEGY_ID = "baseline-no-trade"
    required_timeframes = (Timeframe.H1,)
    min_history_candles = 1

    @property
    def strategy_id(self) -> str:
        return self.STRATEGY_ID

    @property
    def strategy_version(self) -> str:
        return "v1"

    @classmethod
    def parameter_specs(cls) -> list[ParameterSpec]:
        return []

    def generate_signal(self, context: StrategyContext, features: FeatureSet) -> Signal:
        return hold_signal(
            timestamp=context.as_of,
            market=context.primary_market,
            timeframe=self.required_timeframes[0],
            strategy_id=self.strategy_id,
            strategy_version=self.strategy_version,
            reason="baseline: never trades",
            data_timestamp=features.candles[-1].close_time,
        )


class NaiveMomentumStrategy(IStrategy):
    """BUY when price is simply higher than it was `lookback` bars ago;
    CLOSE when it is lower — no indicators, no confirmation, deliberately
    the simplest possible directional rule (contrast with
    `app.strategies.momentum.MomentumStrategy`, which requires ROC/RSI/volume
    confirmation)."""

    STRATEGY_ID = "baseline-naive-momentum"
    required_timeframes = (Timeframe.H1,)
    min_history_candles = 15

    @property
    def strategy_id(self) -> str:
        return self.STRATEGY_ID

    @property
    def strategy_version(self) -> str:
        return "v1"

    @classmethod
    def parameter_specs(cls) -> list[ParameterSpec]:
        return [ParameterSpec("lookback", ParameterType.INT, 10, "Bars to compare against", 2, 200)]

    def generate_signal(self, context: StrategyContext, features: FeatureSet) -> Signal:
        market, ts, tf = context.primary_market, context.as_of, self.required_timeframes[0]
        data_ts = features.candles[-1].close_time
        lookback = self.config.get("lookback", 10)

        if len(features.close) <= lookback:
            return hold_signal(
                timestamp=ts,
                market=market,
                timeframe=tf,
                strategy_id=self.strategy_id,
                strategy_version=self.strategy_version,
                reason="NOT_READY: warm-up",
                data_timestamp=data_ts,
            )

        close = features.close[-1]
        past = features.close[-1 - lookback]
        positive_momentum = close > past

        if positive_momentum and context.position.can_buy():
            return Signal(
                timestamp=ts,
                market=market,
                timeframe=tf,
                strategy_id=self.strategy_id,
                strategy_version=self.strategy_version,
                action=SignalAction.BUY,
                strength=SignalStrength(strength=0.5, model_confidence=0.5),
                entry_zone=(close * 0.999, close * 1.001),
                regime=MarketRegime.UNKNOWN,
                reason=f"close {close:.4f} > close {lookback} bars ago {past:.4f}",
                data_timestamp=data_ts,
            )
        if not positive_momentum and context.position.can_sell():
            return Signal(
                timestamp=ts,
                market=market,
                timeframe=tf,
                strategy_id=self.strategy_id,
                strategy_version=self.strategy_version,
                action=SignalAction.CLOSE,
                strength=SignalStrength(strength=0.5, model_confidence=0.5),
                regime=MarketRegime.UNKNOWN,
                reason=f"close {close:.4f} <= close {lookback} bars ago {past:.4f}",
                data_timestamp=data_ts,
            )
        return hold_signal(
            timestamp=ts,
            market=market,
            timeframe=tf,
            strategy_id=self.strategy_id,
            strategy_version=self.strategy_version,
            reason="no position change",
            data_timestamp=data_ts,
        )


class SMACrossoverStrategy(IStrategy):
    """Textbook fast/slow simple-moving-average crossover — the canonical
    "simple moving-average strategy" baseline."""

    STRATEGY_ID = "baseline-sma-crossover"
    required_timeframes = (Timeframe.H1,)
    min_history_candles = 55

    @property
    def strategy_id(self) -> str:
        return self.STRATEGY_ID

    @property
    def strategy_version(self) -> str:
        return "v1"

    @classmethod
    def parameter_specs(cls) -> list[ParameterSpec]:
        return [
            ParameterSpec("fast_period", ParameterType.INT, 10, "Fast SMA period", 2, 200),
            ParameterSpec("slow_period", ParameterType.INT, 50, "Slow SMA period", 3, 400),
        ]

    def generate_signal(self, context: StrategyContext, features: FeatureSet) -> Signal:
        market, ts, tf = context.primary_market, context.as_of, self.required_timeframes[0]
        data_ts = features.candles[-1].close_time
        fast_period = self.config.get("fast_period", 10)
        slow_period = self.config.get("slow_period", 50)

        closes = features.close
        fast = ind.sma(closes, fast_period)
        slow = ind.sma(closes, slow_period)

        if (
            len(closes) < slow_period + 1
            or fast[-1] is None
            or slow[-1] is None
            or fast[-2] is None
            or slow[-2] is None
        ):
            return hold_signal(
                timestamp=ts,
                market=market,
                timeframe=tf,
                strategy_id=self.strategy_id,
                strategy_version=self.strategy_version,
                reason="NOT_READY: warm-up",
                data_timestamp=data_ts,
            )

        crossed_up = fast[-2] <= slow[-2] and fast[-1] > slow[-1]
        crossed_down = fast[-2] >= slow[-2] and fast[-1] < slow[-1]
        close = closes[-1]

        if crossed_up and context.position.can_buy():
            return Signal(
                timestamp=ts,
                market=market,
                timeframe=tf,
                strategy_id=self.strategy_id,
                strategy_version=self.strategy_version,
                action=SignalAction.BUY,
                strength=SignalStrength(strength=0.6, model_confidence=0.5),
                entry_zone=(close * 0.999, close * 1.001),
                indicators_used=("SMA",),
                regime=MarketRegime.UNKNOWN,
                reason=f"fast SMA({fast_period}) crossed above slow SMA({slow_period})",
                data_timestamp=data_ts,
            )
        if crossed_down and context.position.can_sell():
            return Signal(
                timestamp=ts,
                market=market,
                timeframe=tf,
                strategy_id=self.strategy_id,
                strategy_version=self.strategy_version,
                action=SignalAction.CLOSE,
                strength=SignalStrength(strength=0.6, model_confidence=0.5),
                indicators_used=("SMA",),
                regime=MarketRegime.UNKNOWN,
                reason=f"fast SMA({fast_period}) crossed below slow SMA({slow_period})",
                data_timestamp=data_ts,
            )
        return hold_signal(
            timestamp=ts,
            market=market,
            timeframe=tf,
            strategy_id=self.strategy_id,
            strategy_version=self.strategy_version,
            reason="no crossover",
            data_timestamp=data_ts,
        )


class NaiveForecastStrategy(IStrategy):
    """Trades in the direction of `app.forecasting.baselines.drift` — the
    mandatory statistical forecast baseline (task spec §"Baseline Systems":
    "Naive forecast") applied directly to price rather than routed through
    the full `ForecastModel`/`ForecastingService` machinery, since a
    baseline should be the simplest possible implementation of its idea."""

    STRATEGY_ID = "baseline-naive-forecast"
    required_timeframes = (Timeframe.H1,)
    min_history_candles = 10

    @property
    def strategy_id(self) -> str:
        return self.STRATEGY_ID

    @property
    def strategy_version(self) -> str:
        return "v1"

    @classmethod
    def parameter_specs(cls) -> list[ParameterSpec]:
        return [
            ParameterSpec(
                "context_window", ParameterType.INT, 20, "Bars of history for drift", 3, 200
            ),
            ParameterSpec(
                "min_expected_move_pct",
                ParameterType.FLOAT,
                0.1,
                "Deadband to avoid noise trades",
                0,
                20,
            ),
        ]

    def generate_signal(self, context: StrategyContext, features: FeatureSet) -> Signal:
        from app.forecasting.baselines import drift

        market, ts, tf = context.primary_market, context.as_of, self.required_timeframes[0]
        data_ts = features.candles[-1].close_time
        window = self.config.get("context_window", 20)
        deadband_pct = self.config.get("min_expected_move_pct", 0.1)

        closes = features.close[-window:]
        if len(closes) < 3:
            return hold_signal(
                timestamp=ts,
                market=market,
                timeframe=tf,
                strategy_id=self.strategy_id,
                strategy_version=self.strategy_version,
                reason="NOT_READY: warm-up",
                data_timestamp=data_ts,
            )

        forecast = drift(tuple(closes), 1)
        last_close = closes[-1]
        expected_move_pct = ((forecast[0] - last_close) / last_close * 100) if last_close else 0.0

        if expected_move_pct > deadband_pct and context.position.can_buy():
            return Signal(
                timestamp=ts,
                market=market,
                timeframe=tf,
                strategy_id=self.strategy_id,
                strategy_version=self.strategy_version,
                action=SignalAction.BUY,
                strength=SignalStrength(strength=0.4, model_confidence=0.3),
                entry_zone=(last_close * 0.999, last_close * 1.001),
                regime=MarketRegime.UNKNOWN,
                reason=f"naive drift forecast expects +{expected_move_pct:.3f}% next bar",
                data_timestamp=data_ts,
            )
        if expected_move_pct < -deadband_pct and context.position.can_sell():
            return Signal(
                timestamp=ts,
                market=market,
                timeframe=tf,
                strategy_id=self.strategy_id,
                strategy_version=self.strategy_version,
                action=SignalAction.CLOSE,
                strength=SignalStrength(strength=0.4, model_confidence=0.3),
                regime=MarketRegime.UNKNOWN,
                reason=f"naive drift forecast expects {expected_move_pct:.3f}% next bar",
                data_timestamp=data_ts,
            )
        return hold_signal(
            timestamp=ts,
            market=market,
            timeframe=tf,
            strategy_id=self.strategy_id,
            strategy_version=self.strategy_version,
            reason=f"expected move {expected_move_pct:.3f}% within deadband",
            data_timestamp=data_ts,
        )


BASELINE_STRATEGIES: dict[str, type[IStrategy]] = {
    BuyAndHoldStrategy.STRATEGY_ID: BuyAndHoldStrategy,
    NoTradeStrategy.STRATEGY_ID: NoTradeStrategy,
    NaiveMomentumStrategy.STRATEGY_ID: NaiveMomentumStrategy,
    SMACrossoverStrategy.STRATEGY_ID: SMACrossoverStrategy,
    NaiveForecastStrategy.STRATEGY_ID: NaiveForecastStrategy,
}
