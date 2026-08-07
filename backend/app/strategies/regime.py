"""Deterministic market regime classification.

Per CLAUDE.md's task instructions: "Use deterministic indicators initially.
Do not use an AI model yet." This classifier is a pure function of a
`FeatureSet` and is independently unit-testable (tests/unit/test_regime.py)
without any strategy involved.

Classification order (first match wins — see docs/strategy-engine.md
"Regime Detection" for the rationale):
  1. Insufficient data                -> UNKNOWN
  2. Volatility extremes (ATR%)       -> HIGH_VOLATILITY / LOW_VOLATILITY
  3. Trend strength (ADX) + direction -> TRENDING_UP / TRENDING_DOWN
  4. Otherwise                        -> SIDEWAYS
Volatility is checked before trend because a high-volatility regime changes
how *any* trend/mean-reversion signal should be treated, regardless of ADX.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.signal import MarketRegime
from app.strategies.features.pipeline import FeatureSet


@dataclass(frozen=True)
class RegimeConfig:
    adx_trend_threshold: float = 25.0
    high_vol_atr_pct_threshold: float = 4.0
    low_vol_atr_pct_threshold: float = 0.8
    ema_trend_lookback: int = 1


@dataclass(frozen=True)
class RegimeResult:
    regime: MarketRegime
    reason: str
    adx: float | None
    atr_pct: float | None


def detect_regime(features: FeatureSet, config: RegimeConfig | None = None) -> RegimeResult:
    cfg = config or RegimeConfig()

    if not features.is_ready("adx", "atr", "ema_fast", "ema_slow", "close"):
        return RegimeResult(MarketRegime.UNKNOWN, "insufficient warm-up data", None, None)

    adx_value = features.latest("adx")
    atr_value = features.latest("atr")
    close = features.latest("close")
    assert (
        isinstance(adx_value, float) and isinstance(atr_value, float) and isinstance(close, float)
    )

    atr_pct = (atr_value / close * 100) if close else None

    if atr_pct is not None and atr_pct >= cfg.high_vol_atr_pct_threshold:
        return RegimeResult(
            MarketRegime.HIGH_VOLATILITY,
            f"ATR% {atr_pct:.2f} >= {cfg.high_vol_atr_pct_threshold}",
            adx_value,
            atr_pct,
        )
    if atr_pct is not None and atr_pct <= cfg.low_vol_atr_pct_threshold:
        return RegimeResult(
            MarketRegime.LOW_VOLATILITY,
            f"ATR% {atr_pct:.2f} <= {cfg.low_vol_atr_pct_threshold}",
            adx_value,
            atr_pct,
        )

    if adx_value >= cfg.adx_trend_threshold:
        ema_fast = features.latest("ema_fast")
        ema_slow = features.latest("ema_slow")
        assert isinstance(ema_fast, float) and isinstance(ema_slow, float)
        if ema_fast > ema_slow:
            return RegimeResult(
                MarketRegime.TRENDING_UP,
                f"ADX {adx_value:.1f} >= {cfg.adx_trend_threshold}, " f"EMA fast > slow",
                adx_value,
                atr_pct,
            )
        return RegimeResult(
            MarketRegime.TRENDING_DOWN,
            f"ADX {adx_value:.1f} >= {cfg.adx_trend_threshold}, " f"EMA fast <= slow",
            adx_value,
            atr_pct,
        )

    return RegimeResult(
        MarketRegime.SIDEWAYS,
        f"ADX {adx_value:.1f} < {cfg.adx_trend_threshold}, no volatility extreme",
        adx_value,
        atr_pct,
    )
