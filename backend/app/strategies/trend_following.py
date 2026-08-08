"""Strategy 1: Trend Following (EMA crossover + ADX + volume confirmation).

BUY when: fast EMA crosses above slow EMA, ADX confirms trend strength, and
volume is above its recent average.
SELL/CLOSE when: fast EMA crosses below slow EMA while holding a position.
Otherwise HOLD.

All thresholds are configurable (see `parameter_specs`) — none are
hard-coded in the decision logic itself.
"""

from __future__ import annotations

from app.domain.signal import MarketRegime, Signal, SignalAction, SignalStrength, hold_signal
from app.strategies.base import IStrategy, ParameterSpec, ParameterType, StrategyContext
from app.strategies.features.pipeline import FeatureSet
from app.strategies.market_types import Timeframe


class TrendFollowingStrategy(IStrategy):
    STRATEGY_ID = "trend-following"
    required_timeframes = (Timeframe.H1,)
    preferred_regimes = (MarketRegime.TRENDING_UP, MarketRegime.TRENDING_DOWN)
    min_history_candles = 60

    @property
    def strategy_id(self) -> str:
        return self.STRATEGY_ID

    @property
    def strategy_version(self) -> str:
        return "v1"

    @classmethod
    def parameter_specs(cls) -> list[ParameterSpec]:
        return [
            ParameterSpec("ema_fast_period", ParameterType.INT, 12, "Fast EMA period", 2, 100),
            ParameterSpec("ema_slow_period", ParameterType.INT, 26, "Slow EMA period", 5, 300),
            ParameterSpec(
                "adx_threshold", ParameterType.FLOAT, 25.0, "Minimum ADX to confirm trend", 0, 100
            ),
            ParameterSpec(
                "min_volume_ratio",
                ParameterType.FLOAT,
                1.0,
                "Minimum current volume / recent average volume ratio",
                0,
                10,
            ),
            ParameterSpec(
                "volume_lookback", ParameterType.INT, 20, "Bars for average-volume baseline", 5, 200
            ),
            ParameterSpec(
                "stop_loss_atr_multiple",
                ParameterType.FLOAT,
                2.0,
                "Stop-loss distance in ATR",
                0.1,
                10,
            ),
            ParameterSpec(
                "take_profit_atr_multiple",
                ParameterType.FLOAT,
                4.0,
                "Take-profit distance in ATR",
                0.1,
                20,
            ),
        ]

    def generate_signal(self, context: StrategyContext, features: FeatureSet) -> Signal:
        market, ts = context.primary_market, context.as_of
        data_ts = features.candles[-1].close_time

        if len(features.candles) < self.min_history_candles:
            return hold_signal(
                timestamp=ts,
                market=market,
                timeframe=self.required_timeframes[0],
                strategy_id=self.strategy_id,
                strategy_version=self.strategy_version,
                reason=f"warm-up: {len(features.candles)}/{self.min_history_candles} candles",
                data_timestamp=data_ts,
            )

        if not features.is_ready("ema_fast", "ema_slow", "adx", "atr"):
            return hold_signal(
                timestamp=ts,
                market=market,
                timeframe=self.required_timeframes[0],
                strategy_id=self.strategy_id,
                strategy_version=self.strategy_version,
                reason="NOT_READY: indicators still warming up",
                data_timestamp=data_ts,
            )

        ema_fast_series, ema_slow_series = features.ema_fast, features.ema_slow
        prev_fast, prev_slow = ema_fast_series[-2], ema_slow_series[-2]
        cur_fast, cur_slow = ema_fast_series[-1], ema_slow_series[-1]
        if prev_fast is None or prev_slow is None or cur_fast is None or cur_slow is None:
            return hold_signal(
                timestamp=ts,
                market=market,
                timeframe=self.required_timeframes[0],
                strategy_id=self.strategy_id,
                strategy_version=self.strategy_version,
                reason="NOT_READY: insufficient EMA history for crossover check",
                data_timestamp=data_ts,
            )

        adx = features.latest("adx")
        atr = features.latest("atr")
        assert isinstance(adx, float) and isinstance(atr, float)
        close = features.close[-1]

        adx_threshold = self.config.get("adx_threshold", 25.0)
        volume_lookback = self.config.get("volume_lookback", 20)
        min_volume_ratio = self.config.get("min_volume_ratio", 1.0)
        recent_volumes = [c.volume for c in features.candles[-volume_lookback:]]
        avg_volume = sum(recent_volumes) / len(recent_volumes) if recent_volumes else 0.0
        cur_volume = features.candles[-1].volume
        volume_ratio = (cur_volume / avg_volume) if avg_volume else 0.0

        crossed_up = prev_fast <= prev_slow and cur_fast > cur_slow
        crossed_down = prev_fast >= prev_slow and cur_fast < cur_slow
        trend_confirmed = adx >= adx_threshold
        volume_confirmed = volume_ratio >= min_volume_ratio

        stop_mult = self.config.get("stop_loss_atr_multiple", 2.0)
        tp_mult = self.config.get("take_profit_atr_multiple", 4.0)

        reasons: list[str] = []
        if crossed_up and trend_confirmed and volume_confirmed and context.position.can_buy():
            reasons = [
                "EMA fast crossed above EMA slow",
                f"ADX {adx:.1f} >= {adx_threshold}",
                f"volume ratio {volume_ratio:.2f} >= {min_volume_ratio}",
                "regime = TRENDING_UP-compatible",
            ]
            return Signal(
                timestamp=ts,
                market=market,
                timeframe=self.required_timeframes[0],
                strategy_id=self.strategy_id,
                strategy_version=self.strategy_version,
                action=SignalAction.BUY,
                strength=SignalStrength(
                    strength=min(1.0, (adx - adx_threshold) / 50 + 0.5),
                    model_confidence=min(1.0, volume_ratio / (min_volume_ratio + 1e-9) * 0.5),
                ),
                entry_zone=(close * 0.999, close * 1.001),
                stop_loss=close - stop_mult * atr,
                take_profit=close + tp_mult * atr,
                features_used=("ema_fast", "ema_slow", "adx", "volume"),
                indicators_used=("EMA", "ADX"),
                regime=MarketRegime.TRENDING_UP,
                reason="; ".join(reasons),
                data_timestamp=data_ts,
            )

        if crossed_down and context.position.can_sell():
            reasons = ["EMA fast crossed below EMA slow", "closing trend-following position"]
            return Signal(
                timestamp=ts,
                market=market,
                timeframe=self.required_timeframes[0],
                strategy_id=self.strategy_id,
                strategy_version=self.strategy_version,
                action=SignalAction.CLOSE,
                strength=SignalStrength(strength=0.7, model_confidence=0.6),
                features_used=("ema_fast", "ema_slow"),
                indicators_used=("EMA",),
                regime=MarketRegime.TRENDING_DOWN,
                reason="; ".join(reasons),
                data_timestamp=data_ts,
            )

        return hold_signal(
            timestamp=ts,
            market=market,
            timeframe=self.required_timeframes[0],
            strategy_id=self.strategy_id,
            strategy_version=self.strategy_version,
            reason="no confirmed EMA crossover with trend+volume confirmation",
            data_timestamp=data_ts,
        )
