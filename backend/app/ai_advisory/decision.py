"""`LLMDecisionContext` — the validated, structured output of an LLM analysis.

Split into two types, deliberately:

- `LLMRawDecision` is exactly the JSON Schema the model is constrained to
  produce (`schema.py`). It contains only fields the model can legitimately
  assess from the evidence it was shown.
- `LLMDecisionContext` wraps a validated `LLMRawDecision` with envelope
  fields the *system* populates (model id, model version, timestamp, prompt
  version, evidence id/version, config version, cost/latency) — never
  self-reported by the model. A model claiming to be a different model than
  it was actually routed to is a hallucination risk, not a fact to trust.

Per the task: the LLM does NOT determine position size, does NOT override
risk limits, and returns a `LLMDecisionContext`, never an `Order`.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field, model_validator

from app.ai_advisory.evidence import DataQualityStatus
from app.domain.signal import SignalAction

DECISION_SCHEMA_VERSION = "decision-analysis-v1"

#: Task requirement "ACTION ENUM": only these four values are ever accepted.
DecisionAction = SignalAction


class ExpectedDirection(str, Enum):
    UP = "UP"
    DOWN = "DOWN"
    SIDEWAYS = "SIDEWAYS"
    UNKNOWN = "UNKNOWN"


class HoldingPeriodBucket(str, Enum):
    SCALP_MINUTES = "SCALP_MINUTES"
    SHORT_HOURS = "SHORT_HOURS"
    MEDIUM_DAYS = "MEDIUM_DAYS"
    LONG_WEEKS_PLUS = "LONG_WEEKS_PLUS"
    UNKNOWN = "UNKNOWN"


class DecisionStatus(str, Enum):
    """Task requirement "DECISION AUDIT TRAIL" field `Status`."""

    VALID = "VALID"
    REJECTED_INVALID_SCHEMA = "REJECTED_INVALID_SCHEMA"
    REJECTED_NUMERIC_SANITY = "REJECTED_NUMERIC_SANITY"
    REJECTED_UNKNOWN_ENUM = "REJECTED_UNKNOWN_ENUM"
    PROVIDER_ERROR = "PROVIDER_ERROR"
    BUDGET_EXCEEDED = "BUDGET_EXCEEDED"
    RATE_LIMITED = "RATE_LIMITED"
    FALLBACK_NO_LLM = "FALLBACK_NO_LLM"


class LLMRawDecision(BaseModel):
    """Exactly what the model is asked to produce — see `schema.py` for the
    JSON Schema this corresponds to and `validator.py` for validation."""

    model_config = {"frozen": True, "extra": "forbid"}

    action: DecisionAction
    analysis_confidence: float = Field(ge=0, le=1)
    expected_direction: ExpectedDirection
    supporting_evidence: tuple[str, ...] = ()
    contradicting_evidence: tuple[str, ...] = ()
    market_regime_assessment: str
    forecast_assessment: str
    strategy_assessment: str
    risk_observations: tuple[str, ...] = ()
    recommended_entry_zone: tuple[float, float] | None = None
    recommended_stop_zone: tuple[float, float] | None = None
    recommended_take_profit_zone: tuple[float, float] | None = None
    recommended_holding_period: HoldingPeriodBucket = HoldingPeriodBucket.UNKNOWN
    reasoning_summary: str
    uncertainty: float = Field(ge=0, le=1)
    warnings: tuple[str, ...] = ()
    data_quality: DataQualityStatus

    @model_validator(mode="after")
    def _zone_ordering(self) -> LLMRawDecision:
        for name, zone in (
            ("recommended_entry_zone", self.recommended_entry_zone),
            ("recommended_stop_zone", self.recommended_stop_zone),
            ("recommended_take_profit_zone", self.recommended_take_profit_zone),
        ):
            if zone is not None and zone[0] > zone[1]:
                raise ValueError(f"{name} must be (low, high) with low <= high")
        return self


class LLMDecisionContext(BaseModel):
    """The full, auditable decision record. Immutable once created — a
    post-trade analysis (`post_trade.py`) may reference it but must never
    rewrite it (task requirement "Do NOT allow this analysis to rewrite
    historical decisions")."""

    model_config = {"frozen": True}

    decision_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    market: str
    timestamp: datetime

    # Reproducibility envelope (task requirement "PROMPT VERSIONING") —
    # system-populated, never model-reported.
    evidence_id: str
    evidence_version: str
    prompt_version: str
    model: str
    model_version: str
    config_version: str

    status: DecisionStatus
    decision: LLMRawDecision | None = None
    failure_reason: str | None = None

    # Cost/latency tracking (task requirement "COST TRACKING").
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_usd: float = 0.0
    latency_ms: float = 0.0
    provider: str = ""

    @model_validator(mode="after")
    def _decision_present_iff_valid(self) -> LLMDecisionContext:
        if self.status is DecisionStatus.VALID and self.decision is None:
            raise ValueError("a VALID decision must include the parsed `decision` payload")
        if self.status is not DecisionStatus.VALID and self.decision is not None:
            raise ValueError("a non-VALID decision must not carry a parsed `decision` payload")
        return self

    @property
    def action(self) -> DecisionAction:
        """Safe accessor: falls back to HOLD (never a guess at BUY/SELL) when
        no valid decision exists — task's fallback policy applied at the
        type level so callers can't accidentally read a rejected decision as
        actionable."""
        return self.decision.action if self.decision is not None else DecisionAction.HOLD
