"""Strategy 4: Breakout (recent range breakout + volume/volatility expansion).

BUY when close breaks above the highest high of the last N candles
*excluding the current candle* (avoids using the candle's own extreme to
justify itself — a subtle look-ahead trap), confirmed by volume expansion
and volatility expansion (ATR rising).
CLOSE when price falls back inside the prior range while holding.
"""

from __future__ import annotations

from app.domain.signal import MarketRegime, Signal, SignalAction, SignalStrength, hold_signal
from app.strategies.base import IStrategy, ParameterSpec, ParameterType, StrategyContext
from app.strategies.features.pipeline import FeatureSet
from app.strategies.market_types import Timeframe


class BreakoutStrategy(IStrategy):
    STRATEGY_ID = "breakout"
    required_timeframes = (Timeframe.H1,)
    preferred_regimes = (MarketRegime.HIGH_VOLATILITY,)
    min_history_candles = 40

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
                "lookback_period",
                ParameterType.INT,
                20,
                "Range lookback (bars, excludes current)",
                5,
                200,
            ),
            ParameterSpec(
                "min_volume_expansion",
                ParameterType.FLOAT,
                1.3,
                "Min current/avg volume ratio",
                1.0,
                10,
            ),
            ParameterSpec(
                "min_atr_expansion",
                ParameterType.FLOAT,
                1.1,
                "Min current ATR / ATR N bars ago",
                1.0,
                5,
            ),
            ParameterSpec(
                "atr_compare_lookback",
                ParameterType.INT,
                10,
                "Bars back to compare ATR expansion",
                1,
                100,
            ),
            ParameterSpec(
                "stop_loss_atr_multiple",
                ParameterType.FLOAT,
                1.5,
                "Stop-loss distance in ATR",
                0.1,
                10,
            ),
        ]

    def generate_signal(self, context: StrategyContext, features: FeatureSet) -> Signal:
        market, ts, tf = context.primary_market, context.as_of, self.required_timeframes[0]
        data_ts = features.candles[-1].close_time
        lookback = self.config.get("lookback_period", 20)
        atr_cmp_lookback = self.config.get("atr_compare_lookback", 10)

        min_needed = max(self.min_history_candles, lookback + 1, atr_cmp_lookback + 1)
        if len(features.candles) < min_needed or not features.is_ready("atr"):
            return hold_signal(
                timestamp=ts,
                market=market,
                timeframe=tf,
                strategy_id=self.strategy_id,
                strategy_version=self.strategy_version,
                reason="NOT_READY: warm-up or ATR not ready",
                data_timestamp=data_ts,
            )

        # Range strictly BEFORE the current candle — never let the breakout
        # candle's own high/low define the level it's supposedly breaking.
        prior_candles = features.candles[-(lookback + 1) : -1]
        range_high = max(c.high for c in prior_candles)
        range_low = min(c.low for c in prior_candles)

        current = features.candles[-1]
        close = current.close

        avg_volume = sum(c.volume for c in prior_candles) / len(prior_candles)
        volume_ratio = (current.volume / avg_volume) if avg_volume else 0.0
        min_volume_expansion = self.config.get("min_volume_expansion", 1.3)

        atr_now = features.atr[-1]
        atr_before = features.atr[-1 - atr_cmp_lookback]
        if atr_now is None or atr_before is None or atr_before == 0:
            return hold_signal(
                timestamp=ts,
                market=market,
                timeframe=tf,
                strategy_id=self.strategy_id,
                strategy_version=self.strategy_version,
                reason="NOT_READY: ATR expansion comparison unavailable",
                data_timestamp=data_ts,
            )
        atr_expansion = atr_now / atr_before
        min_atr_expansion = self.config.get("min_atr_expansion", 1.1)

        breakout_up = close > range_high
        volume_confirmed = volume_ratio >= min_volume_expansion
        volatility_confirmed = atr_expansion >= min_atr_expansion

        if breakout_up and volume_confirmed and volatility_confirmed and context.position.can_buy():
            stop_mult = self.config.get("stop_loss_atr_multiple", 1.5)
            return Signal(
                timestamp=ts,
                market=market,
                timeframe=tf,
                strategy_id=self.strategy_id,
                strategy_version=self.strategy_version,
                action=SignalAction.BUY,
                strength=SignalStrength(
                    strength=(
                        min(1.0, (close - range_high) / range_high + 0.4) if range_high else 0.4
                    ),
                    model_confidence=min(1.0, (volume_ratio + atr_expansion) / 4),
                ),
                entry_zone=(close * 0.999, close * 1.002),
                stop_loss=range_high - stop_mult * atr_now,
                features_used=("high", "low", "volume", "atr"),
                indicators_used=("N-bar range", "Volume", "ATR"),
                regime=MarketRegime.HIGH_VOLATILITY,
                reason=(
                    f"close {close:.4f} broke above {lookback}-bar range high {range_high:.4f}; "
                    f"volume ratio {volume_ratio:.2f} >= {min_volume_expansion}; "
                    f"ATR expansion {atr_expansion:.2f}x >= {min_atr_expansion}x"
                ),
                data_timestamp=data_ts,
            )

        if close < range_low and context.position.can_sell():
            return Signal(
                timestamp=ts,
                market=market,
                timeframe=tf,
                strategy_id=self.strategy_id,
                strategy_version=self.strategy_version,
                action=SignalAction.CLOSE,
                strength=SignalStrength(strength=0.55, model_confidence=0.5),
                features_used=("high", "low"),
                indicators_used=("N-bar range",),
                regime=MarketRegime.UNKNOWN,
                reason=f"price fell back below prior range low {range_low:.4f}",
                data_timestamp=data_ts,
            )

        return hold_signal(
            timestamp=ts,
            market=market,
            timeframe=tf,
            strategy_id=self.strategy_id,
            strategy_version=self.strategy_version,
            reason="no confirmed breakout with volume+volatility expansion",
            data_timestamp=data_ts,
        )
