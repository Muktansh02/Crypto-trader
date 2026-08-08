"""Risk Engine domain models: decisions, configuration-adjacent value types,
exposure/capital snapshots, and circuit-breaker/emergency-stop events.

Per CLAUDE.md's decision pipeline (Strategy -> Forecast -> AI Analysis -> Risk
-> Execution), the Risk Engine is the mandatory, non-bypassable gate between
Decision Context and an Order Proposal. It can only ever REJECT, REDUCE, or
APPROVE what it is asked for -- never increase requested size. That guarantee
is enforced structurally below (see `RiskDecision._validate_never_increases`),
not just by convention.

See `RISK_ENGINE.md` and `docs/risk-engine.md` for the full specification.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, model_validator

_EPSILON = 1e-9


class RiskStatus(str, Enum):
    APPROVED = "APPROVED"
    REDUCED = "REDUCED"
    REJECTED = "REJECTED"


class RiskProfileName(str, Enum):
    CONSERVATIVE = "CONSERVATIVE"
    BALANCED = "BALANCED"
    AGGRESSIVE = "AGGRESSIVE"
    CUSTOM = "CUSTOM"


class SizingMethod(str, Enum):
    FIXED_CAPITAL = "FIXED_CAPITAL"
    FIXED_PERCENTAGE = "FIXED_PERCENTAGE"
    RISK_PER_TRADE = "RISK_PER_TRADE"
    VOLATILITY_ADJUSTED = "VOLATILITY_ADJUSTED"
    ATR_BASED = "ATR_BASED"
    CONFIDENCE_ADJUSTED = "CONFIDENCE_ADJUSTED"
    LIQUIDITY_ADJUSTED = "LIQUIDITY_ADJUSTED"


class CircuitBreakerType(str, Enum):
    DAILY_LOSS = "DAILY_LOSS"
    MAX_DRAWDOWN = "MAX_DRAWDOWN"
    RAPID_LOSS = "RAPID_LOSS"
    ABNORMAL_VOLATILITY = "ABNORMAL_VOLATILITY"
    ABNORMAL_SPREAD = "ABNORMAL_SPREAD"
    MARKET_DATA_FAILURE = "MARKET_DATA_FAILURE"
    EXECUTION_FAILURE = "EXECUTION_FAILURE"
    REPEATED_STRATEGY_LOSS = "REPEATED_STRATEGY_LOSS"
    SYSTEM_HEALTH = "SYSTEM_HEALTH"


class RuleSeverity(str, Enum):
    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


class TriggeredRule(BaseModel):
    """One risk rule that fired during evaluation -- the atomic unit of the
    mandatory `RiskDecision` explanation (never approve/reduce/reject
    silently, see RISK_ENGINE.md 'No Silent Overrides')."""

    model_config = {"frozen": True}

    rule_id: str
    description: str
    severity: RuleSeverity
    detail: str = ""


class RiskDecision(BaseModel):
    """The authoritative, auditable output of one Risk Engine evaluation.

    Structural safety guarantee: `approved_quantity` can never exceed
    `requested_quantity` and `approved_capital` can never exceed
    `requested_capital` -- the Risk Engine can only shrink or veto, never
    expand, what it was asked to approve. This is checked on every
    construction, not just at call sites.
    """

    model_config = {"frozen": True}

    decision_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    timestamp: datetime
    market: str
    strategy_id: str
    signal_action: str
    original_signal_id: str | None = None

    requested_quantity: float = Field(ge=0)
    approved_quantity: float = Field(ge=0)
    requested_capital: float = Field(ge=0)
    approved_capital: float = Field(ge=0)

    risk_score: float = Field(ge=0, le=1)
    status: RiskStatus
    reason: str
    triggered_rules: tuple[TriggeredRule, ...] = ()

    max_allowed_exposure: float = Field(ge=0)
    stop_loss: float | None = None
    take_profit: float | None = None
    risk_reward_ratio: float | None = None
    expected_loss: float | None = None
    expected_gain: float | None = None
    sizing_method: SizingMethod | None = None

    configuration_version: int

    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_never_increases(self) -> RiskDecision:
        if self.approved_quantity > self.requested_quantity + _EPSILON:
            raise ValueError(
                "Risk Engine violation: approved_quantity "
                f"({self.approved_quantity}) exceeds requested_quantity "
                f"({self.requested_quantity})"
            )
        if self.approved_capital > self.requested_capital + _EPSILON:
            raise ValueError(
                "Risk Engine violation: approved_capital "
                f"({self.approved_capital}) exceeds requested_capital "
                f"({self.requested_capital})"
            )
        if self.status is RiskStatus.REJECTED and (
            self.approved_quantity > _EPSILON or self.approved_capital > _EPSILON
        ):
            raise ValueError("a REJECTED decision must have zero approved quantity/capital")
        if self.status is RiskStatus.APPROVED and not self.triggered_rules:
            pass  # APPROVED with no triggered rules is the normal case
        return self

    @property
    def was_reduced(self) -> bool:
        return self.status is RiskStatus.REDUCED

    @property
    def is_tradeable(self) -> bool:
        return (
            self.status in (RiskStatus.APPROVED, RiskStatus.REDUCED) and self.approved_quantity > 0
        )


class CapitalSnapshot(BaseModel):
    """Point-in-time view of the capital ledger (see `app/risk/state.py`)."""

    model_config = {"frozen": True}

    total_trading_capital: float = Field(ge=0)
    reserved_capital: float = Field(ge=0)
    available_capital: float = Field(ge=0)
    deployed_capital: float = Field(ge=0)
    cash_reserve_pct: float = Field(ge=0, le=1)
    cash_reserve_amount: float = Field(ge=0)


class ExposureSnapshot(BaseModel):
    """Portfolio-level exposure view, per RISK_ENGINE.md/task 'Portfolio
    Exposure'. `asset_exposure`/`strategy_exposure` are capital amounts
    (quote currency), not percentages, so callers can derive either."""

    model_config = {"frozen": True}

    as_of: datetime
    gross_exposure: float
    net_exposure: float
    asset_exposure: dict[str, float] = Field(default_factory=dict)
    strategy_exposure: dict[str, float] = Field(default_factory=dict)
    available_capital: float
    reserved_capital: float
    unrealized_pnl: float
    realized_pnl_today: float
    drawdown_pct: float
    peak_equity: float
    current_equity: float
    open_position_count: int


class CircuitBreakerState(BaseModel):
    """Current state of a single circuit breaker."""

    model_config = {"frozen": True}

    breaker_type: CircuitBreakerType
    tripped: bool
    tripped_at: datetime | None = None
    reason: str = ""
    current_value: float | None = None
    threshold: float | None = None
    triggered_count: int = 0
    last_triggered_at: datetime | None = None


class CircuitBreakerEvent(BaseModel):
    model_config = {"frozen": True}

    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    breaker_type: CircuitBreakerType
    timestamp: datetime
    action: str  # "TRIPPED" | "RESET"
    reason: str
    detail: str = ""


class EmergencyStopEvent(BaseModel):
    model_config = {"frozen": True}

    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    timestamp: datetime
    activated: bool
    actor: str
    reason: str


class RiskConfigChangeEvent(BaseModel):
    """Audit record for a risk configuration version change (RISK_ENGINE.md
    'Configuration Versioning' / 'No Silent Overrides')."""

    model_config = {"frozen": True}

    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    timestamp: datetime
    from_version: int | None
    to_version: int
    actor: str
    reason: str
