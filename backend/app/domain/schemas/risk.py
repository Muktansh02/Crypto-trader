from __future__ import annotations

import uuid
from decimal import Decimal

from pydantic import Field, field_validator

from app.db.models.enums import TradingMode
from app.db.models.risk import VALID_COMPARISON_OPERATORS, VALID_RISK_ACTIONS
from app.domain.schemas.common import IDTimestampMixin, ORMModel


class RiskProfileCreate(ORMModel):
    mode: TradingMode
    max_position_pct: Decimal = Field(gt=0, le=100)
    max_asset_exposure_pct: Decimal = Field(gt=0, le=100)
    max_strategy_exposure_pct: Decimal = Field(gt=0, le=100)
    max_portfolio_exposure_pct: Decimal = Field(gt=0, le=100)
    max_daily_loss_pct: Decimal = Field(gt=0, le=100)
    max_drawdown_pct: Decimal = Field(gt=0, le=100)
    default_stop_loss_pct: Decimal | None = Field(default=None, gt=0, le=100)


class RiskProfileRead(IDTimestampMixin, ORMModel):
    strategy_id: uuid.UUID
    mode: TradingMode
    max_position_pct: Decimal
    max_asset_exposure_pct: Decimal
    max_strategy_exposure_pct: Decimal
    max_portfolio_exposure_pct: Decimal
    max_daily_loss_pct: Decimal
    max_drawdown_pct: Decimal
    default_stop_loss_pct: Decimal | None
    is_active: bool


class RiskRuleCreate(ORMModel):
    rule_type: str = Field(min_length=1, max_length=100)
    threshold_value: Decimal | None = None
    comparison_operator: str | None = None
    action: str
    priority: int = Field(default=100, ge=0, le=32767)
    is_enabled: bool = True

    @field_validator("action")
    @classmethod
    def _valid_action(cls, value: str) -> str:
        if value not in VALID_RISK_ACTIONS:
            raise ValueError(f"action must be one of {VALID_RISK_ACTIONS}")
        return value

    @field_validator("comparison_operator")
    @classmethod
    def _valid_operator(cls, value: str | None) -> str | None:
        if value is not None and value not in VALID_COMPARISON_OPERATORS:
            raise ValueError(f"comparison_operator must be one of {VALID_COMPARISON_OPERATORS}")
        return value


class RiskRuleRead(IDTimestampMixin, ORMModel):
    risk_profile_id: uuid.UUID
    rule_type: str
    threshold_value: Decimal | None
    comparison_operator: str | None
    action: str
    priority: int
    is_enabled: bool
