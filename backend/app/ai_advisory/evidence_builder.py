"""Builds a `DecisionEvidence` packet from real Strategy Engine outputs plus
caller-supplied context for the layers that don't exist in this repository
yet (forecast, portfolio, risk, liquidity, news).

This is the reuse seam: `build_evidence` takes real `Signal` objects
(`app.domain.signal.Signal`) straight from the Strategy Engine — it does not
recompute indicators or re-derive regime, it only reshapes already-computed,
already-tested outputs into the standardized evidence contract.
"""

from __future__ import annotations

from datetime import datetime

from app.ai_advisory.evidence import (
    DataQualityStatus,
    DecisionEvidence,
    EvidenceFreshness,
    ForecastEvidence,
    LiquidityEvidence,
    NewsItem,
    PortfolioEvidence,
    PositionEvidence,
    RecentTradePerformance,
    RiskContextEvidence,
    StrategySignalEvidence,
)
from app.domain.position import PositionState
from app.domain.signal import MarketRegime, Signal
from app.strategies.market_types import Timeframe


def signals_to_evidence(
    signals: list[Signal], *, as_of: datetime, source: str = "strategy-engine"
) -> tuple[StrategySignalEvidence, ...]:
    """Reshape real `Signal`s into evidence — never re-evaluates them."""
    return tuple(
        StrategySignalEvidence(
            strategy_id=s.strategy_id,
            strategy_version=s.strategy_version,
            action=s.action,
            strength=s.strength.strength,
            confidence=s.strength.model_confidence,
            reason=s.reason,
            freshness=EvidenceFreshness(
                timestamp=s.data_timestamp, source=source, max_age_seconds=120.0
            ),
        )
        for s in signals
    )


def positions_to_evidence(positions: list[PositionState]) -> tuple[PositionEvidence, ...]:
    return tuple(
        PositionEvidence(
            market=p.market,
            side=p.side,
            quantity=p.quantity,
            average_entry_price=p.average_entry_price,
            allocated_fraction=p.allocated_fraction,
            pending_order=p.pending_order,
        )
        for p in positions
        if not p.is_flat
    )


def default_risk_context(
    as_of: datetime, *, source: str = "risk-engine-placeholder"
) -> RiskContextEvidence:
    """`ROADMAP.md` Phase 5 (Risk Engine) does not exist yet. Ahead of that
    phase, callers get an explicit, conservative placeholder rather than a
    missing field — the LLM must always see *some* risk context, and this
    value is documented in `docs/llm-architecture.md` as not yet backed by a
    real Risk Engine."""
    return RiskContextEvidence(
        max_position_fraction=0.0,
        daily_loss_limit_breached=False,
        kill_switch_active=True,
        freshness=EvidenceFreshness(timestamp=as_of, source=source, max_age_seconds=1e9),
    )


def default_portfolio(
    as_of: datetime, *, source: str = "portfolio-service-placeholder"
) -> PortfolioEvidence:
    """`ROADMAP.md` Phase 13 (Portfolio Management) does not exist yet — see
    `default_risk_context` for the same rationale."""
    return PortfolioEvidence(
        current_exposure_fraction=0.0,
        available_capital=0.0,
        open_positions=(),
        freshness=EvidenceFreshness(timestamp=as_of, source=source, max_age_seconds=1e9),
    )


def build_evidence(
    *,
    market: str,
    timeframe: Timeframe,
    as_of: datetime,
    current_price: float,
    price_source: str,
    regime: MarketRegime,
    regime_timestamp: datetime,
    strategy_signals: list[Signal],
    recent_returns_pct: dict[str, float] | None = None,
    volatility_atr_pct: float | None = None,
    volume: float | None = None,
    trend_metrics: dict[str, float | None] | None = None,
    momentum_metrics: dict[str, float | None] | None = None,
    forecast: ForecastEvidence | None = None,
    liquidity: LiquidityEvidence | None = None,
    recent_trade_performance: RecentTradePerformance | None = None,
    portfolio: PortfolioEvidence | None = None,
    risk_context: RiskContextEvidence | None = None,
    news: list[NewsItem] | None = None,
    price_max_age_seconds: float = 10.0,
) -> DecisionEvidence:
    """Assemble a `DecisionEvidence` packet. Every "not yet implemented" input
    (forecast/portfolio/risk/liquidity/news) defaults to `None`/a documented
    placeholder rather than a fabricated value — never invent evidence."""
    data_quality_notes: list[str] = []
    data_quality = DataQualityStatus.GOOD
    if not strategy_signals:
        data_quality = DataQualityStatus.INSUFFICIENT
        data_quality_notes.append("no strategy signals supplied")
    if forecast is None:
        data_quality_notes.append("forecast unavailable (Phase 8 Forecasting not implemented)")

    evidence = DecisionEvidence(
        timestamp=as_of,
        market=market,
        timeframe=timeframe,
        current_price=current_price,
        price_freshness=EvidenceFreshness(
            timestamp=as_of, source=price_source, max_age_seconds=price_max_age_seconds
        ),
        recent_returns_pct=recent_returns_pct or {},
        volatility_atr_pct=volatility_atr_pct,
        volume=volume,
        trend_metrics=trend_metrics or {},
        momentum_metrics=momentum_metrics or {},
        regime=regime,
        regime_freshness=EvidenceFreshness(
            timestamp=regime_timestamp, source="regime-detector", max_age_seconds=300.0
        ),
        strategy_signals=signals_to_evidence(strategy_signals, as_of=as_of),
        forecast=forecast,
        liquidity=liquidity,
        recent_trade_performance=recent_trade_performance,
        portfolio=portfolio or default_portfolio(as_of),
        risk_context=risk_context or default_risk_context(as_of),
        news=tuple(news or ()),
        data_quality=data_quality,
        data_quality_notes=tuple(data_quality_notes),
    )
    stale = evidence.stale_items()
    if stale and evidence.data_quality is DataQualityStatus.GOOD:
        evidence = evidence.model_copy(
            update={
                "data_quality": DataQualityStatus.DEGRADED,
                "data_quality_notes": (*evidence.data_quality_notes, f"stale items: {stale}"),
            }
        )
    return evidence
