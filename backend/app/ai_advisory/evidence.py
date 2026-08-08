"""`DecisionEvidence` — the standardized, structured packet handed to the LLM.

Task's core design principle: never hand the model a "should I buy BTC?"
prompt with a data dump. Every field here is a deterministic computation or
a direct pass-through of an existing typed object (Strategy Engine
`Signal`/`MarketRegime`/`PositionState`) — the LLM is asked to *evaluate*
this evidence, never to compute indicators or invent facts it lacks.

Reuses `app.domain.market`/`app.domain.signal`/`app.domain.position` rather
than re-deriving parallel models, per `CLAUDE.md` "reuse an existing module
before creating a new one."

Everything here is frozen/read-only, mirroring the Strategy Engine's safety
posture (`docs/strategy-engine.md` §11): an evidence packet cannot carry an
exchange adapter, DB session, or credential — see
`app/ai_advisory/security_guard.py` for the structural check.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, model_validator

from app.domain.position import PendingOrderState, PositionSide
from app.domain.signal import MarketRegime, SignalAction
from app.strategies.market_types import Timeframe

EVIDENCE_SCHEMA_VERSION = "evidence-v1"


class DataQualityStatus(str, Enum):
    """Freshness/completeness gate applied to the whole evidence packet.

    Distinct from `DecisionQuality` (`policy.py`), which additionally
    factors in cross-source *agreement*, not just data hygiene.
    """

    GOOD = "GOOD"
    DEGRADED = "DEGRADED"
    STALE = "STALE"
    INSUFFICIENT = "INSUFFICIENT"


class EvidenceFreshness(BaseModel):
    """Per-item freshness metadata — task requirement "DATA FRESHNESS":
    every evidence item must carry timestamp, source, age, and validity."""

    model_config = {"frozen": True}

    timestamp: datetime
    source: str
    max_age_seconds: float

    def age_seconds(self, as_of: datetime) -> float:
        return max(0.0, (as_of - self.timestamp).total_seconds())

    def is_stale(self, as_of: datetime) -> bool:
        return self.age_seconds(as_of) > self.max_age_seconds


class StrategySignalEvidence(BaseModel):
    """One strategy's contribution, derived directly from a real `Signal`."""

    model_config = {"frozen": True}

    strategy_id: str
    strategy_version: str
    action: SignalAction
    strength: float = Field(ge=0, le=1)
    confidence: float = Field(ge=0, le=1)
    reason: str
    freshness: EvidenceFreshness


class ForecastEvidence(BaseModel):
    """Optional forecast input. `ROADMAP.md` Phase 8 (Forecasting Models) is
    not implemented in this repository yet, so this is populated only when a
    caller supplies one (e.g. from a future `ForecastingService` or a
    research script) — never fabricated here or by the LLM."""

    model_config = {"frozen": True}

    expected_return_pct: float
    direction: SignalAction
    uncertainty: float = Field(ge=0, le=1)
    prediction_interval_low_pct: float | None = None
    prediction_interval_high_pct: float | None = None
    horizon_seconds: int
    freshness: EvidenceFreshness


class LiquidityEvidence(BaseModel):
    model_config = {"frozen": True}

    spread_bps: float = Field(ge=0)
    top_of_book_volume: float = Field(ge=0)
    freshness: EvidenceFreshness


class PositionEvidence(BaseModel):
    model_config = {"frozen": True}

    market: str
    side: PositionSide
    quantity: float = Field(ge=0)
    average_entry_price: float | None = None
    allocated_fraction: float = Field(ge=0, le=1)
    pending_order: PendingOrderState


class PortfolioEvidence(BaseModel):
    """Deliberately narrow: exposure/capital figures only. No account
    identifiers, no credentials — see `security_guard.py`."""

    model_config = {"frozen": True}

    current_exposure_fraction: float = Field(ge=0, le=1)
    available_capital: float = Field(ge=0)
    open_positions: tuple[PositionEvidence, ...] = ()
    freshness: EvidenceFreshness


class RiskContextEvidence(BaseModel):
    """Read-only summary of risk state. `ROADMAP.md` Phase 5 (Risk Engine)
    is not implemented yet; callers ahead of that phase pass conservative
    placeholder values (e.g. `kill_switch_active=False`,
    `daily_loss_limit_breached=False`) — never omitted, since the LLM must
    always see *some* risk context per the task's "RISK CONTEXT" field."""

    model_config = {"frozen": True}

    max_position_fraction: float = Field(ge=0, le=1)
    daily_loss_limit_breached: bool
    kill_switch_active: bool
    freshness: EvidenceFreshness


class NewsItem(BaseModel):
    """One deduplicated, source-attributed news/sentiment item.

    Task requirement: news must be timestamped, source-attributed,
    deduplicated, freshness-scored, and validated before it ever reaches a
    prompt — and is treated as untrusted external content, never
    instructions (`prompts.py` enforces this at the prompt-construction
    layer, not here)."""

    model_config = {"frozen": True}

    headline: str
    source: str
    freshness: EvidenceFreshness

    @model_validator(mode="after")
    def _bounded_headline(self) -> NewsItem:
        if len(self.headline) > 500:
            raise ValueError("headline exceeds 500 chars — reject rather than truncate silently")
        return self


class RecentTradePerformance(BaseModel):
    model_config = {"frozen": True}

    trade_count: int = Field(ge=0)
    win_rate: float | None = Field(default=None, ge=0, le=1)
    average_return_pct: float | None = None
    freshness: EvidenceFreshness


class DecisionEvidence(BaseModel):
    """The complete, standardized evidence packet — the *only* thing the LLM
    is shown. See `docs/llm-architecture.md` §Evidence Schema."""

    model_config = {"frozen": True}

    evidence_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    evidence_version: str = EVIDENCE_SCHEMA_VERSION
    timestamp: datetime
    market: str
    timeframe: Timeframe

    current_price: float = Field(gt=0)
    price_freshness: EvidenceFreshness
    recent_returns_pct: dict[str, float] = Field(default_factory=dict)
    volatility_atr_pct: float | None = None
    volume: float | None = Field(default=None, ge=0)

    trend_metrics: dict[str, float | None] = Field(default_factory=dict)
    momentum_metrics: dict[str, float | None] = Field(default_factory=dict)

    regime: MarketRegime
    regime_freshness: EvidenceFreshness

    strategy_signals: tuple[StrategySignalEvidence, ...] = ()
    forecast: ForecastEvidence | None = None
    liquidity: LiquidityEvidence | None = None
    recent_trade_performance: RecentTradePerformance | None = None

    portfolio: PortfolioEvidence
    risk_context: RiskContextEvidence

    news: tuple[NewsItem, ...] = ()

    data_quality: DataQualityStatus = DataQualityStatus.GOOD
    data_quality_notes: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _no_future_freshness(self) -> DecisionEvidence:
        for f in self._all_freshness():
            if f.timestamp > self.timestamp:
                raise ValueError(
                    f"evidence item timestamp {f.timestamp} is after evidence "
                    f"timestamp {self.timestamp} (look-ahead)"
                )
        return self

    def _all_freshness(self) -> list[EvidenceFreshness]:
        items = [self.price_freshness, self.regime_freshness]
        items += [s.freshness for s in self.strategy_signals]
        if self.forecast is not None:
            items.append(self.forecast.freshness)
        if self.liquidity is not None:
            items.append(self.liquidity.freshness)
        if self.recent_trade_performance is not None:
            items.append(self.recent_trade_performance.freshness)
        items.append(self.portfolio.freshness)
        items.append(self.risk_context.freshness)
        items += [n.freshness for n in self.news]
        return items

    def stale_items(self) -> list[str]:
        """Names of evidence items whose age exceeds their own max_age —
        surfaced to the LLM explicitly (task requirement: "The LLM must be
        explicitly informed when information is stale")."""
        stale: list[str] = []
        if self.price_freshness.is_stale(self.timestamp):
            stale.append("current_price")
        if self.regime_freshness.is_stale(self.timestamp):
            stale.append("regime")
        for s in self.strategy_signals:
            if s.freshness.is_stale(self.timestamp):
                stale.append(f"strategy_signal:{s.strategy_id}")
        if self.forecast is not None and self.forecast.freshness.is_stale(self.timestamp):
            stale.append("forecast")
        if self.liquidity is not None and self.liquidity.freshness.is_stale(self.timestamp):
            stale.append("liquidity")
        if self.portfolio.freshness.is_stale(self.timestamp):
            stale.append("portfolio")
        if self.risk_context.freshness.is_stale(self.timestamp):
            stale.append("risk_context")
        for n in self.news:
            if n.freshness.is_stale(self.timestamp):
                stale.append(f"news:{n.source}")
        return stale

    def fingerprint(self) -> str:
        """Stable content hash used as the cache key basis (`cache.py`) and
        for the audit trail's "Evidence ID" linkage. Two evidence packets
        with the same fingerprint are, for caching purposes, the same
        market situation."""
        payload = self.model_dump(mode="json", exclude={"evidence_id"})
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode()).hexdigest()

    def to_compact_dict(self) -> dict[str, Any]:
        """Compact, prompt-ready representation — task requirement "Use
        structured compact prompts" / "Avoid sending raw historical
        datasets". No candle series, no orderbook dump: summaries only."""
        as_of = self.timestamp
        return {
            "market": self.market,
            "timeframe": self.timeframe.value,
            "as_of": self.timestamp.isoformat(),
            "current_price": self.current_price,
            "price_age_seconds": round(self.price_freshness.age_seconds(as_of), 1),
            "recent_returns_pct": self.recent_returns_pct,
            "volatility_atr_pct": self.volatility_atr_pct,
            "volume": self.volume,
            "trend_metrics": self.trend_metrics,
            "momentum_metrics": self.momentum_metrics,
            "regime": self.regime.value,
            "regime_age_seconds": round(self.regime_freshness.age_seconds(as_of), 1),
            "strategy_signals": [
                {
                    "strategy_id": s.strategy_id,
                    "action": s.action.value,
                    "strength": s.strength,
                    "confidence": s.confidence,
                    "reason": s.reason,
                    "age_seconds": round(s.freshness.age_seconds(as_of), 1),
                }
                for s in self.strategy_signals
            ],
            "forecast": (
                None
                if self.forecast is None
                else {
                    "expected_return_pct": self.forecast.expected_return_pct,
                    "direction": self.forecast.direction.value,
                    "uncertainty": self.forecast.uncertainty,
                    "prediction_interval_pct": [
                        self.forecast.prediction_interval_low_pct,
                        self.forecast.prediction_interval_high_pct,
                    ],
                    "horizon_seconds": self.forecast.horizon_seconds,
                    "age_seconds": round(self.forecast.freshness.age_seconds(as_of), 1),
                }
            ),
            "liquidity": (
                None
                if self.liquidity is None
                else {
                    "spread_bps": self.liquidity.spread_bps,
                    "top_of_book_volume": self.liquidity.top_of_book_volume,
                    "age_seconds": round(self.liquidity.freshness.age_seconds(as_of), 1),
                }
            ),
            "recent_trade_performance": (
                None
                if self.recent_trade_performance is None
                else {
                    "trade_count": self.recent_trade_performance.trade_count,
                    "win_rate": self.recent_trade_performance.win_rate,
                    "average_return_pct": self.recent_trade_performance.average_return_pct,
                }
            ),
            "portfolio": {
                "current_exposure_fraction": self.portfolio.current_exposure_fraction,
                "available_capital": self.portfolio.available_capital,
                "open_positions": [
                    {
                        "market": p.market,
                        "side": p.side.value,
                        "quantity": p.quantity,
                        "allocated_fraction": p.allocated_fraction,
                        "pending_order": p.pending_order.value,
                    }
                    for p in self.portfolio.open_positions
                ],
            },
            "risk_context": {
                "max_position_fraction": self.risk_context.max_position_fraction,
                "daily_loss_limit_breached": self.risk_context.daily_loss_limit_breached,
                "kill_switch_active": self.risk_context.kill_switch_active,
            },
            "news": [
                {
                    "headline": n.headline,
                    "source": n.source,
                    "age_seconds": round(n.freshness.age_seconds(as_of), 1),
                }
                for n in self.news
            ],
            "data_quality": self.data_quality.value,
            "data_quality_notes": list(self.data_quality_notes),
            "stale_items": self.stale_items(),
        }
