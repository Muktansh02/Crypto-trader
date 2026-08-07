"""Strategy 3: Mean Reversion (Bollinger Bands + RSI + distance-from-MA).

BUY when price closes below the lower Bollinger Band, RSI confirms oversold,
and the market is NOT in a strong trend or high-volatility regime (mean
reversion is unreliable in those conditions — this is checked explicitly,
per CLAUDE.md: "The strategy must recognize when mean reversion is
inappropriate").
CLOSE when price reverts back to/above the middle band while holding.
"""

from __future__ import annotations

from app.domain.signal import MarketRegime, Signal, SignalAction, SignalStrength, hold_signal
from app.strategies.base import IStrategy, ParameterSpec, ParameterType, StrategyContext
from app.strategies.features.pipeline import FeatureSet
from app.strategies.market_types import Timeframe
from app.strategies.regime import RegimeConfig, detect_regime


class MeanReversionStrategy(IStrategy):
    STRATEGY_ID = "mean-reversion"
    required_timeframes = (Timeframe.H1,)
    preferred_regimes = (MarketRegime.SIDEWAYS,)
    min_history_candles = 45

    @property
    def strategy_id(self) -> str:
        return self.STRATEGY_ID

    @property
    def strategy_version(self) -> str:
        return "v1"

    @classmethod
    def parameter_specs(cls) -> list[ParameterSpec]:
        return [
            ParameterSpec("bb_period", ParameterType.INT, 20, "Bollinger Bands period", 5, 200),
            ParameterSpec(
                "bb_std", ParameterType.FLOAT, 2.0, "Bollinger Bands std-dev multiple", 0.5, 5
            ),
            ParameterSpec(
                "rsi_oversold", ParameterType.FLOAT, 30.0, "RSI oversold threshold for entry", 0, 50
            ),
            ParameterSpec(
                "max_adx_for_reversion",
                ParameterType.FLOAT,
                20.0,
                "Skip mean reversion above this ADX (too trendy)",
                0,
                100,
            ),
            ParameterSpec(
                "max_atr_pct_for_reversion",
                ParameterType.FLOAT,
                4.0,
                "Skip mean reversion above this ATR%% (too volatile)",
                0,
                50,
            ),
        ]

    def generate_signal(self, context: StrategyContext, features: FeatureSet) -> Signal:
        market, ts, tf = context.primary_market, context.as_of, self.required_timeframes[0]
        data_ts = features.candles[-1].close_time

        if len(features.candles) < self.min_history_candles or not features.is_ready(
            "bb_lower", "bb_middle", "rsi", "adx", "atr"
        ):
            return hold_signal(
                timestamp=ts,
                market=market,
                timeframe=tf,
                strategy_id=self.strategy_id,
                strategy_version=self.strategy_version,
                reason="NOT_READY: warm-up or indicators not ready",
                data_timestamp=data_ts,
            )

        regime_result = detect_regime(features, RegimeConfig())
        max_adx = self.config.get("max_adx_for_reversion", 20.0)
        max_atr_pct = self.config.get("max_atr_pct_for_reversion", 4.0)
        adx = features.latest("adx")
        atr_latest = features.latest("atr")
        assert isinstance(adx, float) and isinstance(atr_latest, float)
        atr_pct = (atr_latest / features.close[-1] * 100) if features.close[-1] else 0.0

        if (
            regime_result.regime in (MarketRegime.HIGH_VOLATILITY,)
            or adx > max_adx
            or atr_pct > max_atr_pct
        ):
            return hold_signal(
                timestamp=ts,
                market=market,
                timeframe=tf,
                strategy_id=self.strategy_id,
                strategy_version=self.strategy_version,
                reason=(
                    f"mean reversion unsuitable: regime={regime_result.regime}, "
                    f"ADX={adx:.1f} (max {max_adx}), ATR%={atr_pct:.2f} (max {max_atr_pct})"
                ),
                data_timestamp=data_ts,
                regime=regime_result.regime,
            )

        close = features.close[-1]
        bb_lower = features.latest("bb_lower")
        bb_middle = features.latest("bb_middle")
        rsi = features.latest("rsi")
        assert (
            isinstance(bb_lower, float) and isinstance(bb_middle, float) and isinstance(rsi, float)
        )
        rsi_oversold = self.config.get("rsi_oversold", 30.0)

        if close <= bb_lower and rsi <= rsi_oversold and context.position.can_buy():
            return Signal(
                timestamp=ts,
                market=market,
                timeframe=tf,
                strategy_id=self.strategy_id,
                strategy_version=self.strategy_version,
                action=SignalAction.BUY,
                strength=SignalStrength(
                    strength=min(1.0, (bb_lower - close) / bb_lower + 0.3) if bb_lower else 0.3,
                    model_confidence=min(1.0, (rsi_oversold - rsi) / rsi_oversold + 0.2),
                ),
                entry_zone=(close * 0.999, close * 1.001),
                take_profit=bb_middle,
                features_used=("bb_lower", "bb_middle", "rsi", "adx", "atr"),
                indicators_used=("Bollinger Bands", "RSI", "ADX", "ATR"),
                regime=regime_result.regime,
                reason=(
                    f"close {close:.4f} <= lower band {bb_lower:.4f}; "
                    f"RSI {rsi:.1f} <= {rsi_oversold}; "
                    f"regime {regime_result.regime} suitable for reversion"
                ),
                data_timestamp=data_ts,
            )

        if close >= bb_middle and context.position.can_sell():
            return Signal(
                timestamp=ts,
                market=market,
                timeframe=tf,
                strategy_id=self.strategy_id,
                strategy_version=self.strategy_version,
                action=SignalAction.CLOSE,
                strength=SignalStrength(strength=0.6, model_confidence=0.55),
                features_used=("bb_middle",),
                indicators_used=("Bollinger Bands",),
                regime=regime_result.regime,
                reason=f"price reverted to/above middle band {bb_middle:.4f}",
                data_timestamp=data_ts,
            )

        return hold_signal(
            timestamp=ts,
            market=market,
            timeframe=tf,
            strategy_id=self.strategy_id,
            strategy_version=self.strategy_version,
            reason="no oversold band touch with RSI confirmation",
            data_timestamp=data_ts,
            regime=regime_result.regime,
        )
