"""`TradeDecision`: the single auditable record one `DecisionPipeline.evaluate()`
call produces — `ROADMAP.md` Phase 10's acceptance criterion is that *every*
decision (traded or not) is reconstructable from it, including each
contributing signal and the risk check outcome.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any

from app.ai_advisory.decision import LLMDecisionContext
from app.ai_advisory.policy import PolicyOutcome
from app.domain.risk import RiskDecision as RiskEngineDecision
from app.domain.signal import Signal
from app.forecasting.schema import Forecast
from app.strategies.market_types import Timeframe


class DecisionOutcome(str, Enum):
    """Every value a `DecisionPipeline.evaluate()` call can terminate in.
    Exactly one applies per decision — see `TradeDecision.outcome`."""

    NO_SIGNAL = "NO_SIGNAL"  # strategy produced HOLD; pipeline stopped there
    POLICY_HOLD = "POLICY_HOLD"  # Strategy+Forecast+LLM combination downgraded to HOLD
    RISK_REJECTED = "RISK_REJECTED"  # RiskEngine vetoed the proposal entirely
    RISK_APPROVED_EXECUTED = "RISK_APPROVED_EXECUTED"  # full requested size executed
    RISK_REDUCED_EXECUTED = "RISK_REDUCED_EXECUTED"  # partial size executed
    EXECUTION_FAILED = "EXECUTION_FAILED"  # risk-approved but the demo order failed
    SKIPPED_DUPLICATE = "SKIPPED_DUPLICATE"  # deduplicated against a recent equivalent decision
    SKIPPED_COOLDOWN = "SKIPPED_COOLDOWN"  # market/strategy still in post-exit cooldown


@dataclass(frozen=True)
class TradeDecision:
    decision_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    as_of: datetime = field(default_factory=lambda: datetime.now(tz=None))
    market: str = ""
    timeframe: Timeframe | None = None
    strategy_id: str = ""

    strategy_signal: Signal | None = None
    forecast: Forecast | None = None
    ai_decision: LLMDecisionContext | None = None
    policy_outcome: PolicyOutcome | None = None
    risk_decision: RiskEngineDecision | None = None

    outcome: DecisionOutcome = DecisionOutcome.NO_SIGNAL
    reason: str = ""
    order_id: str | None = None
    filled_quantity: float | None = None

    def to_audit_payload(self) -> dict[str, Any]:
        """JSON-safe representation for `ExecutionEvent.payload` — the
        Decision Audit Log this trunk already has a table for (see
        `docs/decision-pipeline.md` for why no new table was added)."""
        return {
            "decision_id": self.decision_id,
            "as_of": self.as_of.isoformat(),
            "market": self.market,
            "timeframe": self.timeframe.value if self.timeframe is not None else None,
            "strategy_id": self.strategy_id,
            "outcome": self.outcome.value,
            "reason": self.reason,
            "order_id": self.order_id,
            "filled_quantity": (
                float(self.filled_quantity) if self.filled_quantity is not None else None
            ),
            "strategy_signal": (
                self.strategy_signal.model_dump(mode="json")
                if self.strategy_signal is not None
                else None
            ),
            "forecast": (
                self.forecast.model_dump(mode="json") if self.forecast is not None else None
            ),
            "ai_decision": (
                self.ai_decision.model_dump(mode="json") if self.ai_decision is not None else None
            ),
            "policy_outcome": (
                {
                    "stance": self.policy_outcome.stance.value,
                    "suggested_action": self.policy_outcome.suggested_action.value,
                    "explanation": self.policy_outcome.explanation,
                    "agreement_score": self.policy_outcome.agreement.score,
                    "agreement_quality": self.policy_outcome.agreement.quality.value,
                }
                if self.policy_outcome is not None
                else None
            ),
            "risk_decision": (
                self.risk_decision.model_dump(mode="json")
                if self.risk_decision is not None
                else None
            ),
        }
