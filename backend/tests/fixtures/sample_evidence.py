"""Deterministic evidence/signal builders for `app/ai_advisory` tests.

Mirrors `tests/fixtures/sample_candles.py`'s approach: pure functions, no
network access, fully reproducible.
"""

from __future__ import annotations

from datetime import UTC, datetime

from app.ai_advisory.evidence import (
    DataQualityStatus,
    DecisionEvidence,
    EvidenceFreshness,
    ForecastEvidence,
    PortfolioEvidence,
    RiskContextEvidence,
    StrategySignalEvidence,
)
from app.domain.signal import MarketRegime, Signal, SignalAction, SignalStrength
from app.strategies.market_types import Timeframe

AS_OF = datetime(2024, 6, 1, 12, 0, 0, tzinfo=UTC)


def sample_domain_signal(
    *,
    strategy_id: str = "trend-following",
    action: SignalAction = SignalAction.BUY,
    strength: float = 0.8,
    confidence: float = 0.7,
    as_of: datetime = AS_OF,
    reason: str = "EMA fast > EMA slow, ADX confirms trend",
    market: str = "BTCINR",
) -> Signal:
    return Signal(
        timestamp=as_of,
        market=market,
        timeframe=Timeframe.H1,
        strategy_id=strategy_id,
        strategy_version="v1",
        action=action,
        strength=SignalStrength(strength=strength, model_confidence=confidence),
        reason=reason,
        data_timestamp=as_of,
        regime=MarketRegime.TRENDING_UP,
    )


def _freshness(
    as_of: datetime = AS_OF, source: str = "test", max_age: float = 60.0
) -> EvidenceFreshness:
    return EvidenceFreshness(timestamp=as_of, source=source, max_age_seconds=max_age)


def sample_evidence(
    *,
    market: str = "BTCINR",
    as_of: datetime = AS_OF,
    current_price: float = 100.0,
    strategy_signals: tuple[StrategySignalEvidence, ...] | None = None,
    forecast: ForecastEvidence | None = None,
    regime: MarketRegime = MarketRegime.TRENDING_UP,
    data_quality: DataQualityStatus = DataQualityStatus.GOOD,
) -> DecisionEvidence:
    if strategy_signals is None:
        strategy_signals = (
            StrategySignalEvidence(
                strategy_id="trend-following",
                strategy_version="v1",
                action=SignalAction.BUY,
                strength=0.8,
                confidence=0.7,
                reason="EMA fast > EMA slow",
                freshness=_freshness(as_of),
            ),
        )
    return DecisionEvidence(
        timestamp=as_of,
        market=market,
        timeframe=Timeframe.H1,
        current_price=current_price,
        price_freshness=_freshness(as_of, "test-price-feed", 10.0),
        recent_returns_pct={"1h": 0.5, "24h": 2.1},
        volatility_atr_pct=1.2,
        volume=1000.0,
        trend_metrics={"adx": 28.0},
        momentum_metrics={"rsi": 62.0},
        regime=regime,
        regime_freshness=_freshness(as_of, "regime-detector", 300.0),
        strategy_signals=strategy_signals,
        forecast=forecast,
        portfolio=PortfolioEvidence(
            current_exposure_fraction=0.1,
            available_capital=9000.0,
            open_positions=(),
            freshness=_freshness(as_of, "portfolio-placeholder", 1e9),
        ),
        risk_context=RiskContextEvidence(
            max_position_fraction=0.2,
            daily_loss_limit_breached=False,
            kill_switch_active=False,
            freshness=_freshness(as_of, "risk-placeholder", 1e9),
        ),
        data_quality=data_quality,
    )
