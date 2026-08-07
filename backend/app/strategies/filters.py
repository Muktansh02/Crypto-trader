"""Configurable signal filters, data-quality gate, and deduplication.

Order of application (docs/strategy-engine.md "Signal Filters"):
  1. Data Quality Gate       -> DATA_QUALITY_FAILURE
  2. Regime compatibility    -> REGIME_INCOMPATIBLE
  3. Minimum confidence      -> LOW_CONFIDENCE
  4. Minimum reward/risk     -> LOW_REWARD_RISK
  5. Minimum liquidity       -> LOW_LIQUIDITY
  6. Maximum volatility      -> EXCESSIVE_VOLATILITY
  7. Cooldown                -> COOLDOWN_ACTIVE
  8. Duplicate suppression   -> DUPLICATE_SIGNAL
  9. Position awareness      -> POSITION_INELIGIBLE

Any filter that rejects a non-HOLD signal downgrades it to HOLD (never drops
it silently) with an explicit `reason`, preserving auditability. HOLD/CLOSE
signals bypass the trade-oriented filters (liquidity, reward/risk, cooldown)
since they don't open new exposure — CLOSE still passes through the position
filter (must have something to close) and data-quality gate.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from app.domain.position import PositionState
from app.domain.signal import MarketRegime, Signal, SignalAction, SignalStrength
from app.strategies.features.pipeline import DataQualityIssue, FeatureSet, validate_market_data
from app.strategies.market_types import MarketDataWindow

_TRADE_OPENING = (SignalAction.BUY, SignalAction.SELL)


@dataclass(frozen=True)
class FilterConfig:
    min_confidence: float = 0.0
    min_reward_risk_ratio: float | None = None
    min_liquidity_volume: float = 0.0
    max_volatility_atr_pct: float | None = None
    max_spread_pct: float | None = None
    compatible_regimes: tuple[MarketRegime, ...] = ()  # empty = all regimes allowed
    cooldown_seconds: float = 0.0
    dedup_window_seconds: float = 3600.0
    min_history_candles: int = 20
    max_staleness_seconds: float = 3600.0


@dataclass
class _StrategyMarketState:
    last_signal_at: dict[str, datetime] = field(default_factory=dict)
    recent_fingerprints: dict[str, datetime] = field(default_factory=dict)


class SignalFilterChain:
    """Stateful filter chain — tracks cooldown/dedup per (strategy_id, market)."""

    def __init__(self, config: FilterConfig | None = None) -> None:
        self.config = config or FilterConfig()
        self._state: dict[tuple[str, str], _StrategyMarketState] = {}

    def apply(
        self,
        signal: Signal,
        *,
        window: MarketDataWindow,
        features: FeatureSet,
        position: PositionState,
    ) -> Signal:
        cfg = self.config

        quality = validate_market_data(
            window,
            min_candles=cfg.min_history_candles,
            max_staleness_seconds=cfg.max_staleness_seconds,
        )
        if not quality.ok:
            return self._downgrade(
                signal, f"DATA_QUALITY_FAILURE: {quality.issue}: {quality.detail}"
            )

        if signal.action is SignalAction.HOLD:
            return signal

        if cfg.compatible_regimes and signal.regime not in cfg.compatible_regimes:
            return self._downgrade(
                signal,
                f"REGIME_INCOMPATIBLE: signal regime {signal.regime} "
                f"not in {cfg.compatible_regimes}",
            )

        if signal.action in _TRADE_OPENING:
            if signal.strength.model_confidence < cfg.min_confidence:
                return self._downgrade(
                    signal,
                    f"LOW_CONFIDENCE: {signal.strength.model_confidence:.2f} "
                    f"< {cfg.min_confidence}",
                )

            if cfg.min_reward_risk_ratio is not None:
                rr = _reward_risk(signal)
                if rr is None or rr < cfg.min_reward_risk_ratio:
                    return self._downgrade(
                        signal,
                        f"LOW_REWARD_RISK: {rr} < {cfg.min_reward_risk_ratio} "
                        "(or stop/target not set)",
                    )

            latest_volume = window.latest.volume if window.latest else 0.0
            if latest_volume < cfg.min_liquidity_volume:
                return self._downgrade(
                    signal, f"LOW_LIQUIDITY: volume {latest_volume} < {cfg.min_liquidity_volume}"
                )

            if cfg.max_volatility_atr_pct is not None and features.is_ready("atr"):
                atr = features.latest("atr")
                close = features.close[-1] if features.close else None
                if isinstance(atr, float) and close:
                    atr_pct = atr / close * 100
                    if atr_pct > cfg.max_volatility_atr_pct:
                        return self._downgrade(
                            signal,
                            f"EXCESSIVE_VOLATILITY: ATR% {atr_pct:.2f} "
                            f"> {cfg.max_volatility_atr_pct}",
                        )

        state = self._state.setdefault((signal.strategy_id, signal.market), _StrategyMarketState())

        if signal.action in _TRADE_OPENING and cfg.cooldown_seconds > 0:
            last = state.last_signal_at.get(signal.market)
            if (
                last is not None
                and (signal.timestamp - last).total_seconds() < cfg.cooldown_seconds
            ):
                elapsed = (signal.timestamp - last).total_seconds()
                return self._downgrade(
                    signal,
                    f"COOLDOWN_ACTIVE: last signal {elapsed:.0f}s ago < {cfg.cooldown_seconds}s",
                )

        fingerprint = signal.fingerprint()
        self._purge_expired_fingerprints(state, signal.timestamp)
        if fingerprint in state.recent_fingerprints:
            return self._downgrade(
                signal, f"DUPLICATE_SIGNAL: fingerprint {fingerprint} seen recently"
            )

        if signal.action is SignalAction.BUY and not position.can_buy():
            return self._downgrade(
                signal, "POSITION_INELIGIBLE: cannot BUY (already allocated or pending order)"
            )
        if signal.action in (SignalAction.SELL, SignalAction.CLOSE) and not position.can_sell():
            return self._downgrade(
                signal, "POSITION_INELIGIBLE: cannot SELL/CLOSE (no position or pending order)"
            )

        state.last_signal_at[signal.market] = signal.timestamp
        state.recent_fingerprints[fingerprint] = signal.timestamp
        return signal

    def _purge_expired_fingerprints(self, state: _StrategyMarketState, now: datetime) -> None:
        window = timedelta(seconds=self.config.dedup_window_seconds)
        expired = [fp for fp, ts in state.recent_fingerprints.items() if now - ts > window]
        for fp in expired:
            del state.recent_fingerprints[fp]

    @staticmethod
    def _downgrade(signal: Signal, reason: str) -> Signal:
        return signal.model_copy(
            update={
                "action": SignalAction.HOLD,
                "strength": SignalStrength(strength=0.0, model_confidence=0.0),
                "reason": reason,
            }
        )


def _reward_risk(signal: Signal) -> float | None:
    if signal.stop_loss is None or signal.take_profit is None or signal.entry_zone is None:
        return None
    entry = sum(signal.entry_zone) / 2
    risk = abs(entry - signal.stop_loss)
    reward = abs(signal.take_profit - entry)
    if risk == 0:
        return None
    return reward / risk


__all__ = ["DataQualityIssue", "FilterConfig", "SignalFilterChain"]
