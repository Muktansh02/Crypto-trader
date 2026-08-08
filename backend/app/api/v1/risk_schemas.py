"""Request/response schemas for the Risk Engine API layer.

Same scope note as `app/api/v1/schemas.py`: no auth, no persistence -- see
`docs/risk-engine.md` Sec 13 and `API_REFERENCE.md` Sec 6.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class SignalIn(BaseModel):
    market: str
    timeframe: str = "1h"
    strategy_id: str
    strategy_version: str = "v1"
    action: str
    strength: float = Field(ge=0, le=1, default=0.5)
    confidence: float = Field(ge=0, le=1, default=0.5)
    entry_zone: tuple[float, float] | None = None
    stop_loss: float | None = None
    take_profit: float | None = None
    regime: str = "UNKNOWN"
    reason: str = ""
    timestamp: datetime
    data_timestamp: datetime


class PositionIn(BaseModel):
    market: str
    side: str = "FLAT"
    quantity: float = Field(ge=0, default=0.0)
    average_entry_price: float | None = None
    allocated_fraction: float = Field(ge=0, le=1, default=0.0)


class EvaluateRequest(BaseModel):
    as_of: datetime
    strategy_id: str
    signal: SignalIn
    position: PositionIn
    current_price: float = Field(gt=0)
    entry_price: float | None = Field(default=None, gt=0)
    recent_volume: float | None = Field(default=None, ge=0)
    spread_abs: float | None = Field(default=None, ge=0)
    spread_pct: float | None = Field(default=None, ge=0)
    expected_slippage_pct: float | None = Field(default=None, ge=0)
    atr: float | None = Field(default=None, ge=0)
    atr_pct: float | None = Field(default=None, ge=0)
    evidence_agreement_score: float | None = Field(default=None, ge=0, le=1)
    requested_capital: float | None = Field(default=None, ge=0)
    market_data_timestamp: datetime
    portfolio_state_timestamp: datetime
    forecast_timestamp: datetime | None = None
    llm_timestamp: datetime | None = None
    orderbook_timestamp: datetime | None = None
    correlated_markets: tuple[str, ...] = ()
    correlation_scores: dict[str, float] = Field(default_factory=dict)
    allow_missing_stop_loss: bool = False
    portfolio_state_consistent: bool = True


class ProfileRequest(BaseModel):
    profile: str  # CONSERVATIVE | BALANCED | AGGRESSIVE
    total_capital: float = Field(gt=0)
    actor: str
    reason: str


class EmergencyStopRequest(BaseModel):
    activate: bool
    actor: str
    reason: str


class KillSwitchRequest(BaseModel):
    enabled: bool


class EquityUpdateRequest(BaseModel):
    equity: float = Field(ge=0)
    at: datetime


class RecordExitRequest(BaseModel):
    market: str
    strategy_id: str
    exit_notional: float = Field(ge=0)
    realized_pnl: float
    at: datetime
    was_stop_loss: bool = False
    reservation_id: str | None = None


class CircuitBreakerResetRequest(BaseModel):
    reason: str = "manual reset"
    at: datetime
