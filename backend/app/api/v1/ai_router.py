"""In-process AI Advisory API router.

No auth, no persistence beyond the process-lifetime `AuditTrail` — same
scope note as `app/api/v1/router.py`. Uses `MockLLMProvider` (no network
call, no spend) unless `LLM_OPENROUTER_API_KEY` is set, so this router is
safe to exercise/test without any real cost by default.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.ai_advisory.agreement import compute_agreement
from app.ai_advisory.config import default_config
from app.ai_advisory.engine import EngineDependencies, LLMIntelligenceEngine
from app.ai_advisory.evidence import (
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
from app.ai_advisory.evidence_builder import default_portfolio, default_risk_context
from app.ai_advisory.policy import DefaultDecisionPolicy
from app.ai_advisory.providers.mock import MockLLMProvider
from app.ai_advisory.providers.openrouter import OpenRouterProvider

from . import ai_schemas as schemas

router = APIRouter(prefix="/api/v1/ai")

_engine: LLMIntelligenceEngine | None = None


def _build_engine() -> LLMIntelligenceEngine:
    config = default_config()
    provider = (
        OpenRouterProvider(config=config)
        if config.openrouter_api_key.get_secret_value()
        else MockLLMProvider()
    )
    return LLMIntelligenceEngine(EngineDependencies(provider=provider, config=config))


def get_engine() -> LLMIntelligenceEngine:
    global _engine
    if _engine is None:
        _engine = _build_engine()
    return _engine


def _freshness(f: schemas.FreshnessIn) -> EvidenceFreshness:
    return EvidenceFreshness(
        timestamp=f.timestamp, source=f.source, max_age_seconds=f.max_age_seconds
    )


def _to_evidence(body: schemas.EvidenceIn) -> DecisionEvidence:
    portfolio = (
        PortfolioEvidence(
            current_exposure_fraction=body.portfolio.current_exposure_fraction,
            available_capital=body.portfolio.available_capital,
            open_positions=tuple(
                PositionEvidence(
                    market=p.market,
                    side=p.side,
                    quantity=p.quantity,
                    average_entry_price=p.average_entry_price,
                    allocated_fraction=p.allocated_fraction,
                    pending_order=p.pending_order,
                )
                for p in body.portfolio.open_positions
            ),
            freshness=_freshness(body.portfolio.freshness),
        )
        if body.portfolio is not None
        else default_portfolio(body.timestamp)
    )
    risk_context = (
        RiskContextEvidence(
            max_position_fraction=body.risk_context.max_position_fraction,
            daily_loss_limit_breached=body.risk_context.daily_loss_limit_breached,
            kill_switch_active=body.risk_context.kill_switch_active,
            freshness=_freshness(body.risk_context.freshness),
        )
        if body.risk_context is not None
        else default_risk_context(body.timestamp)
    )
    try:
        return DecisionEvidence(
            timestamp=body.timestamp,
            market=body.market,
            timeframe=body.timeframe,
            current_price=body.current_price,
            price_freshness=_freshness(body.price_freshness),
            recent_returns_pct=body.recent_returns_pct,
            volatility_atr_pct=body.volatility_atr_pct,
            volume=body.volume,
            trend_metrics=body.trend_metrics,
            momentum_metrics=body.momentum_metrics,
            regime=body.regime,
            regime_freshness=_freshness(body.regime_freshness),
            strategy_signals=tuple(
                StrategySignalEvidence(
                    strategy_id=s.strategy_id,
                    strategy_version=s.strategy_version,
                    action=s.action,
                    strength=s.strength,
                    confidence=s.confidence,
                    reason=s.reason,
                    freshness=_freshness(s.freshness),
                )
                for s in body.strategy_signals
            ),
            forecast=(
                ForecastEvidence(
                    expected_return_pct=body.forecast.expected_return_pct,
                    direction=body.forecast.direction,
                    uncertainty=body.forecast.uncertainty,
                    prediction_interval_low_pct=body.forecast.prediction_interval_low_pct,
                    prediction_interval_high_pct=body.forecast.prediction_interval_high_pct,
                    horizon_seconds=body.forecast.horizon_seconds,
                    freshness=_freshness(body.forecast.freshness),
                )
                if body.forecast is not None
                else None
            ),
            liquidity=(
                LiquidityEvidence(
                    spread_bps=body.liquidity.spread_bps,
                    top_of_book_volume=body.liquidity.top_of_book_volume,
                    freshness=_freshness(body.liquidity.freshness),
                )
                if body.liquidity is not None
                else None
            ),
            recent_trade_performance=(
                RecentTradePerformance(
                    trade_count=body.recent_trade_performance.trade_count,
                    win_rate=body.recent_trade_performance.win_rate,
                    average_return_pct=body.recent_trade_performance.average_return_pct,
                    freshness=_freshness(body.recent_trade_performance.freshness),
                )
                if body.recent_trade_performance is not None
                else None
            ),
            portfolio=portfolio,
            risk_context=risk_context,
            news=tuple(
                NewsItem(headline=n.headline, source=n.source, freshness=_freshness(n.freshness))
                for n in body.news
            ),
            data_quality=body.data_quality,
            data_quality_notes=tuple(body.data_quality_notes),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/analyze", response_model=schemas.AnalyzeResponse)
async def analyze(request: schemas.AnalyzeRequest) -> schemas.AnalyzeResponse:
    engine = get_engine()
    evidence = _to_evidence(request.evidence)
    decision_ctx = await engine.analyze(evidence, mode=request.mode)

    agreement = compute_agreement(evidence, decision_ctx.decision)
    policy_outcome = DefaultDecisionPolicy().combine(evidence, decision_ctx.decision)

    d = decision_ctx.decision
    return schemas.AnalyzeResponse(
        decision_id=decision_ctx.decision_id,
        market=decision_ctx.market,
        status=decision_ctx.status.value,
        action=decision_ctx.action,
        analysis_confidence=d.analysis_confidence if d else None,
        expected_direction=d.expected_direction.value if d else None,
        reasoning_summary=d.reasoning_summary if d else None,
        warnings=list(d.warnings) if d else [],
        data_quality=d.data_quality.value if d else None,
        evidence_agreement_score=agreement.score,
        decision_quality=agreement.quality.value,
        policy_stance=policy_outcome.stance.value,
        model=decision_ctx.model,
        prompt_version=decision_ctx.prompt_version,
        evidence_version=decision_ctx.evidence_version,
        config_version=decision_ctx.config_version,
        estimated_cost_usd=decision_ctx.estimated_cost_usd,
        latency_ms=decision_ctx.latency_ms,
        failure_reason=decision_ctx.failure_reason,
    )


@router.get("/decisions", response_model=list[schemas.DecisionSummaryOut])
def list_decisions(market: str | None = None, limit: int = 50) -> list[schemas.DecisionSummaryOut]:
    engine = get_engine()
    decisions = engine.audit.list(market=market, limit=limit)
    return [
        schemas.DecisionSummaryOut(
            decision_id=d.decision_id,
            market=d.market,
            timestamp=d.timestamp,
            status=d.status.value,
            action=d.action,
            model=d.model,
            estimated_cost_usd=d.estimated_cost_usd,
        )
        for d in decisions
    ]


@router.get("/decisions/{decision_id}", response_model=schemas.AnalyzeResponse)
def get_decision(decision_id: str) -> schemas.AnalyzeResponse:
    engine = get_engine()
    decision_ctx = engine.audit.get(decision_id)
    if decision_ctx is None:
        raise HTTPException(status_code=404, detail=f"unknown decision_id {decision_id!r}")
    d = decision_ctx.decision
    return schemas.AnalyzeResponse(
        decision_id=decision_ctx.decision_id,
        market=decision_ctx.market,
        status=decision_ctx.status.value,
        action=decision_ctx.action,
        analysis_confidence=d.analysis_confidence if d else None,
        expected_direction=d.expected_direction.value if d else None,
        reasoning_summary=d.reasoning_summary if d else None,
        warnings=list(d.warnings) if d else [],
        data_quality=d.data_quality.value if d else None,
        evidence_agreement_score=None,
        decision_quality=None,
        policy_stance=None,
        model=decision_ctx.model,
        prompt_version=decision_ctx.prompt_version,
        evidence_version=decision_ctx.evidence_version,
        config_version=decision_ctx.config_version,
        estimated_cost_usd=decision_ctx.estimated_cost_usd,
        latency_ms=decision_ctx.latency_ms,
        failure_reason=decision_ctx.failure_reason,
    )


@router.get("/budget", response_model=schemas.BudgetStatusOut)
def budget_status() -> schemas.BudgetStatusOut:
    engine = get_engine()
    return schemas.BudgetStatusOut(
        daily_spend_usd=engine.budget.daily_spend_usd,
        daily_budget_usd=engine.config.daily_budget_usd,
        monthly_spend_usd=engine.budget.monthly_spend_usd,
        monthly_budget_usd=engine.config.monthly_budget_usd,
        cache_size=len(engine.cache),
        cache_hits=engine.cache.hits,
        cache_misses=engine.cache.misses,
    )
