"""Request/response schemas for the in-process AI Advisory API.

SCOPE NOTE (same posture as `app/api/v1/schemas.py`): no auth, no
persistence. Callers supply a fully-formed evidence packet in the request
body — there is no market-data ingestion (`ROADMAP.md` Phase 3) or
forecasting service (Phase 8) to assemble it automatically yet. A default,
in-process `LLMIntelligenceEngine` using `MockLLMProvider` unless
`LLM_OPENROUTER_API_KEY` is configured is used, so this API is exercisable
without any real spend by default — see `docs/llm-architecture.md`.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel

from app.ai_advisory.config import AnalysisMode
from app.ai_advisory.evidence import DataQualityStatus
from app.domain.position import PendingOrderState, PositionSide
from app.domain.signal import MarketRegime, SignalAction
from app.strategies.market_types import Timeframe


class FreshnessIn(BaseModel):
    timestamp: datetime
    source: str
    max_age_seconds: float = 120.0


class StrategySignalEvidenceIn(BaseModel):
    strategy_id: str
    strategy_version: str = "v1"
    action: SignalAction
    strength: float
    confidence: float
    reason: str = ""
    freshness: FreshnessIn


class ForecastEvidenceIn(BaseModel):
    expected_return_pct: float
    direction: SignalAction
    uncertainty: float
    prediction_interval_low_pct: float | None = None
    prediction_interval_high_pct: float | None = None
    horizon_seconds: int
    freshness: FreshnessIn


class LiquidityEvidenceIn(BaseModel):
    spread_bps: float
    top_of_book_volume: float
    freshness: FreshnessIn


class PositionEvidenceIn(BaseModel):
    market: str
    side: PositionSide = PositionSide.FLAT
    quantity: float = 0.0
    average_entry_price: float | None = None
    allocated_fraction: float = 0.0
    pending_order: PendingOrderState = PendingOrderState.NONE


class PortfolioEvidenceIn(BaseModel):
    current_exposure_fraction: float = 0.0
    available_capital: float = 0.0
    open_positions: list[PositionEvidenceIn] = []
    freshness: FreshnessIn


class RiskContextEvidenceIn(BaseModel):
    max_position_fraction: float = 0.0
    daily_loss_limit_breached: bool = False
    kill_switch_active: bool = True
    freshness: FreshnessIn


class NewsItemIn(BaseModel):
    headline: str
    source: str
    freshness: FreshnessIn


class RecentTradePerformanceIn(BaseModel):
    trade_count: int = 0
    win_rate: float | None = None
    average_return_pct: float | None = None
    freshness: FreshnessIn


class EvidenceIn(BaseModel):
    timestamp: datetime
    market: str
    timeframe: Timeframe = Timeframe.H1
    current_price: float
    price_freshness: FreshnessIn
    recent_returns_pct: dict[str, float] = {}
    volatility_atr_pct: float | None = None
    volume: float | None = None
    trend_metrics: dict[str, float | None] = {}
    momentum_metrics: dict[str, float | None] = {}
    regime: MarketRegime = MarketRegime.UNKNOWN
    regime_freshness: FreshnessIn
    strategy_signals: list[StrategySignalEvidenceIn] = []
    forecast: ForecastEvidenceIn | None = None
    liquidity: LiquidityEvidenceIn | None = None
    recent_trade_performance: RecentTradePerformanceIn | None = None
    portfolio: PortfolioEvidenceIn | None = None
    risk_context: RiskContextEvidenceIn | None = None
    news: list[NewsItemIn] = []
    data_quality: DataQualityStatus = DataQualityStatus.GOOD
    data_quality_notes: list[str] = []


class AnalyzeRequest(BaseModel):
    mode: AnalysisMode = AnalysisMode.TRADE_SETUP
    evidence: EvidenceIn


class AnalyzeResponse(BaseModel):
    decision_id: str
    market: str
    status: str
    action: SignalAction
    analysis_confidence: float | None
    expected_direction: str | None
    reasoning_summary: str | None
    warnings: list[str]
    data_quality: str | None
    evidence_agreement_score: float | None
    decision_quality: str | None
    policy_stance: str | None
    model: str
    prompt_version: str
    evidence_version: str
    config_version: str
    estimated_cost_usd: float
    latency_ms: float
    failure_reason: str | None


class DecisionSummaryOut(BaseModel):
    decision_id: str
    market: str
    timestamp: datetime
    status: str
    action: SignalAction
    model: str
    estimated_cost_usd: float


class BudgetStatusOut(BaseModel):
    daily_spend_usd: float
    daily_budget_usd: float
    monthly_spend_usd: float
    monthly_budget_usd: float
    cache_size: int
    cache_hits: int
    cache_misses: int
