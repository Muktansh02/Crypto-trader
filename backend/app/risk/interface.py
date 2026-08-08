"""`RiskDecision` model + `RiskGate` protocol — the non-bypassable checkpoint
every simulated order passes through before `app/execution/demo_engine.py`
is allowed to simulate a fill. See package docstring for scope boundaries.

Authority is strictly one-directional, matching `RISK_ENGINE.md` §1 even at
this minimal scope: a gate may only approve, reduce, or reject — it can
never increase a requested quantity.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from enum import Enum
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.domain.trading import new_id, utcnow


class RiskVerdict(str, Enum):
    APPROVED = "approved"
    REDUCED = "reduced"
    REJECTED = "rejected"


class RiskDecision(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    decision_id: str = Field(default_factory=new_id)
    verdict: RiskVerdict
    reason: str
    risk_score: Decimal = Decimal("0")
    allowed_quantity: Decimal | None = None
    max_exposure_pct: Decimal | None = None
    rules_fired: list[str] = Field(default_factory=list)
    evaluated_at: dt.datetime = Field(default_factory=utcnow)

    @field_validator("risk_score")
    @classmethod
    def _score_bounds(cls, v: Decimal) -> Decimal:
        if not (Decimal(0) <= v <= Decimal(100)):
            raise ValueError("risk_score must be between 0 and 100")
        return v

    @model_validator(mode="after")
    def _reduced_requires_quantity(self) -> RiskDecision:
        if self.verdict == RiskVerdict.REDUCED and self.allowed_quantity is None:
            raise ValueError("a REDUCED verdict must carry allowed_quantity")
        if self.verdict == RiskVerdict.REJECTED and self.allowed_quantity not in (None, Decimal(0)):
            raise ValueError("a REJECTED verdict must not carry a positive allowed_quantity")
        return self


class RiskCheckContext(BaseModel):
    """Everything a gate needs to evaluate one proposed order. Constructed by
    the caller (DemoExecutionEngine) from current account/portfolio state —
    the gate itself never reads the database."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    account_id: str
    symbol: str
    side: str  # "buy" | "sell"
    requested_quantity: Decimal
    estimated_price: Decimal
    available_cash: Decimal
    available_asset_quantity: Decimal
    portfolio_value: Decimal
    current_position_value: Decimal
    open_position_count: int
    is_new_position: bool
    max_position_size_pct: Decimal
    max_open_positions: int
    max_capital_deployed_pct: Decimal


class RiskGate(Protocol):
    def evaluate(self, ctx: RiskCheckContext) -> RiskDecision: ...


class BasicDemoRiskGate:
    """Minimal, deterministic account-level limit enforcement — see module
    docstring for what this deliberately does NOT do."""

    def evaluate(self, ctx: RiskCheckContext) -> RiskDecision:
        rules_fired: list[str] = []

        if ctx.requested_quantity <= 0:
            return RiskDecision(
                verdict=RiskVerdict.REJECTED,
                reason="requested_quantity must be positive",
                allowed_quantity=Decimal(0),
                rules_fired=["non_positive_quantity"],
            )

        if ctx.side == "buy":
            max_affordable = (
                ctx.available_cash / ctx.estimated_price if ctx.estimated_price > 0 else Decimal(0)
            )
            allowed = min(ctx.requested_quantity, max_affordable)
            if allowed <= 0:
                return RiskDecision(
                    verdict=RiskVerdict.REJECTED,
                    reason="insufficient available cash balance",
                    allowed_quantity=Decimal(0),
                    rules_fired=["insufficient_balance"],
                )
            if allowed < ctx.requested_quantity:
                rules_fired.append("insufficient_balance_reduced")
        else:  # sell — bounded by held asset quantity
            allowed = min(ctx.requested_quantity, ctx.available_asset_quantity)
            if allowed <= 0:
                return RiskDecision(
                    verdict=RiskVerdict.REJECTED,
                    reason="insufficient asset balance to sell",
                    allowed_quantity=Decimal(0),
                    rules_fired=["insufficient_asset_balance"],
                )
            if allowed < ctx.requested_quantity:
                rules_fired.append("insufficient_asset_balance_reduced")

        if (
            ctx.is_new_position
            and ctx.side == "buy"
            and ctx.open_position_count >= ctx.max_open_positions
        ):
            return RiskDecision(
                verdict=RiskVerdict.REJECTED,
                reason=(
                    f"max_open_positions limit reached "
                    f"({ctx.open_position_count}/{ctx.max_open_positions})"
                ),
                allowed_quantity=Decimal(0),
                rules_fired=[*rules_fired, "max_open_positions"],
            )

        if ctx.side == "buy" and ctx.portfolio_value > 0:
            max_position_value = (ctx.max_position_size_pct / Decimal(100)) * ctx.portfolio_value
            headroom_value = max_position_value - ctx.current_position_value
            if headroom_value <= 0:
                return RiskDecision(
                    verdict=RiskVerdict.REJECTED,
                    reason="max_position_size_pct already reached for this symbol",
                    allowed_quantity=Decimal(0),
                    rules_fired=[*rules_fired, "max_position_size_pct"],
                )
            headroom_qty = (
                headroom_value / ctx.estimated_price if ctx.estimated_price > 0 else Decimal(0)
            )
            if headroom_qty < allowed:
                allowed = headroom_qty
                rules_fired.append("max_position_size_pct_reduced")

        if ctx.side == "buy" and ctx.portfolio_value > 0:
            max_deployed_value = (ctx.max_capital_deployed_pct / Decimal(100)) * ctx.portfolio_value
            deployed_headroom = max_deployed_value - (ctx.portfolio_value - ctx.available_cash)
            if deployed_headroom <= 0:
                return RiskDecision(
                    verdict=RiskVerdict.REJECTED,
                    reason="max_capital_deployed_pct already reached",
                    allowed_quantity=Decimal(0),
                    rules_fired=[*rules_fired, "max_capital_deployed_pct"],
                )
            deployed_headroom_qty = (
                deployed_headroom / ctx.estimated_price if ctx.estimated_price > 0 else Decimal(0)
            )
            if deployed_headroom_qty < allowed:
                allowed = deployed_headroom_qty
                rules_fired.append("max_capital_deployed_pct_reduced")

        if allowed <= 0:
            return RiskDecision(
                verdict=RiskVerdict.REJECTED,
                reason="no allowed quantity remains after risk checks",
                allowed_quantity=Decimal(0),
                rules_fired=rules_fired or ["no_headroom"],
            )

        if rules_fired:
            return RiskDecision(
                verdict=RiskVerdict.REDUCED,
                reason="one or more risk limits reduced the requested quantity",
                allowed_quantity=allowed,
                rules_fired=rules_fired,
            )

        return RiskDecision(
            verdict=RiskVerdict.APPROVED,
            reason="within all configured limits",
            allowed_quantity=ctx.requested_quantity,
            rules_fired=[],
        )
