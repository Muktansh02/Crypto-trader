"""Strategy 2: Momentum (rate-of-change + RSI + volume, with trend confirmation).

BUY when: ROC and momentum are positive and above threshold, RSI confirms
(not overbought), and volume supports the move.
CLOSE when: momentum turns negative while holding.
"""

from __future__ import annotations

from app.domain.signal import MarketRegime, Signal, SignalAction, SignalStrength, hold_signal
from app.strategies.base import IStrategy, ParameterSpec, ParameterType, StrategyContext
from app.strategies.features.pipeline import FeatureSet
from app.strategies.market_types import Timeframe


class MomentumStrategy(IStrategy):
    STRATEGY_ID = "momentum"
    required_timeframes = (Timeframe.H1,)
    preferred_regimes = (MarketRegime.TRENDING_UP,)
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
            ParameterSpec("roc_period", ParameterType.INT, 10, "Rate-of-change lookback", 2, 100),
            ParameterSpec("momentum_period", ParameterType.INT, 10, "Momentum lookback", 2, 100),
            ParameterSpec(
                "roc_threshold_pct", ParameterType.FLOAT, 2.0, "Minimum ROC%% to signal", 0, 50
            ),
            ParameterSpec(
                "rsi_overbought",
                ParameterType.FLOAT,
                75.0,
                "RSI level considered overbought",
                50,
                100,
            ),
            ParameterSpec(
                "rsi_oversold", ParameterType.FLOAT, 30.0, "RSI level considered oversold", 0, 50
            ),
            ParameterSpec(
                "min_volume_ratio", ParameterType.FLOAT, 1.1, "Min current/avg volume ratio", 0, 10
            ),
            ParameterSpec(
                "volume_lookback", ParameterType.INT, 20, "Bars for average-volume baseline", 5, 200
            ),
        ]

    def generate_signal(self, context: StrategyContext, features: FeatureSet) -> Signal:
        market, ts, tf = context.primary_market, context.as_of, self.required_timeframes[0]
        data_ts = features.candles[-1].close_time

        if len(features.candles) < self.min_history_candles or not features.is_ready(
            "roc", "momentum", "rsi"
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

        roc = features.latest("roc")
        mom = features.latest("momentum")
        rsi = features.latest("rsi")
        assert isinstance(roc, float) and isinstance(mom, float) and isinstance(rsi, float)

        roc_threshold = self.config.get("roc_threshold_pct", 2.0)
        rsi_overbought = self.config.get("rsi_overbought", 75.0)
        rsi_oversold = self.config.get("rsi_oversold", 30.0)
        volume_lookback = self.config.get("volume_lookback", 20)
        min_volume_ratio = self.config.get("min_volume_ratio", 1.1)

        recent_volumes = [c.volume for c in features.candles[-volume_lookback:]]
        avg_volume = sum(recent_volumes) / len(recent_volumes) if recent_volumes else 0.0
        volume_ratio = (features.candles[-1].volume / avg_volume) if avg_volume else 0.0

        close = features.close[-1]
        strong_up_momentum = roc >= roc_threshold and mom > 0
        not_overbought = rsi < rsi_overbought
        volume_confirmed = volume_ratio >= min_volume_ratio

        if (
            strong_up_momentum
            and not_overbought
            and volume_confirmed
            and context.position.can_buy()
        ):
            return Signal(
                timestamp=ts,
                market=market,
                timeframe=tf,
                strategy_id=self.strategy_id,
                strategy_version=self.strategy_version,
                action=SignalAction.BUY,
                strength=SignalStrength(
                    strength=min(1.0, roc / (roc_threshold * 3)),
                    model_confidence=min(1.0, (rsi_overbought - rsi) / rsi_overbought),
                ),
                entry_zone=(close * 0.999, close * 1.001),
                features_used=("roc", "momentum", "rsi", "volume"),
                indicators_used=("ROC", "Momentum", "RSI"),
                regime=MarketRegime.TRENDING_UP,
                reason=(
                    f"ROC {roc:.2f}% >= {roc_threshold}%; momentum positive; "
                    f"RSI {rsi:.1f} < overbought {rsi_overbought}; "
                    f"volume ratio {volume_ratio:.2f} >= {min_volume_ratio}"
                ),
                data_timestamp=data_ts,
            )

        if mom < 0 and rsi <= rsi_oversold + 5 and context.position.can_sell():
            return Signal(
                timestamp=ts,
                market=market,
                timeframe=tf,
                strategy_id=self.strategy_id,
                strategy_version=self.strategy_version,
                action=SignalAction.CLOSE,
                strength=SignalStrength(strength=0.6, model_confidence=0.5),
                features_used=("momentum", "rsi"),
                indicators_used=("Momentum", "RSI"),
                regime=MarketRegime.UNKNOWN,
                reason=f"momentum turned negative ({mom:.4f}); RSI {rsi:.1f} weakening",
                data_timestamp=data_ts,
            )

        return hold_signal(
            timestamp=ts,
            market=market,
            timeframe=tf,
            strategy_id=self.strategy_id,
            strategy_version=self.strategy_version,
            reason="momentum/volume/RSI conditions not jointly satisfied",
            data_timestamp=data_ts,
        )
