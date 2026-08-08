"""`RiskDecisionContext`: everything the Risk Engine is handed for one
evaluation. Deliberately built on top of the *existing* Strategy Engine
domain models (`Signal`, `PositionState`) rather than inventing parallel
ones -- CLAUDE.md's task instructions are explicit about reusing the Strategy
Engine / Signal Engine rather than recreating them.

This is the "Decision Context" input in the RISK_ENGINE.md pipeline diagram:

    Strategies -> Forecast -> LLM -> Decision Context -> RISK ENGINE -> ...

Since the Forecasting Engine (Phase 8) and AI Advisory Layer (Phase 9) do not
exist yet, their timestamp/staleness fields are optional here and simply
skipped by the Data Quality Gate when not supplied -- see
`app/risk/rules.py::check_data_quality`.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.domain.position import PositionState
from app.domain.signal import Signal


class RiskDecisionContext(BaseModel):
    model_config = {"frozen": True, "arbitrary_types_allowed": True}

    as_of: datetime
    strategy_id: str
    signal: Signal
    position: PositionState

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
    forecast_timestamp: datetime | None = None
    strategy_signal_timestamp: datetime | None = None
    llm_timestamp: datetime | None = None
    orderbook_timestamp: datetime | None = None
    portfolio_state_timestamp: datetime

    correlated_markets: tuple[str, ...] = ()
    correlation_scores: dict[str, float] = Field(default_factory=dict)

    allow_missing_stop_loss: bool = False
    portfolio_state_consistent: bool = True

    @property
    def market(self) -> str:
        return self.signal.market

    @property
    def effective_entry_price(self) -> float:
        if self.entry_price is not None:
            return self.entry_price
        if self.signal.entry_zone is not None:
            lo, hi = self.signal.entry_zone
            return (lo + hi) / 2
        return self.current_price

    @property
    def effective_strategy_signal_timestamp(self) -> datetime:
        return self.strategy_signal_timestamp or self.signal.timestamp
