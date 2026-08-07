from __future__ import annotations

import uuid
from decimal import Decimal

from pydantic import Field, field_validator

from app.db.models.enums import StrategyStatus
from app.db.models.strategy import VALID_PARAM_TYPES
from app.domain.schemas.common import IDTimestampMixin, ORMModel


class StrategyCreate(ORMModel):
    name: str = Field(min_length=1, max_length=150)
    description: str | None = None
    strategy_type: str = Field(min_length=1, max_length=100)
    advisory_enabled: bool = False
    advisory_weight: Decimal = Field(default=Decimal(0), ge=0, le=1)


class StrategyRead(IDTimestampMixin, ORMModel):
    owner_id: uuid.UUID
    name: str
    description: str | None
    strategy_type: str
    status: StrategyStatus
    advisory_enabled: bool
    advisory_weight: Decimal


class StrategyParameterCreate(ORMModel):
    version: int = Field(ge=1)
    param_key: str = Field(min_length=1, max_length=100)
    param_value: object
    param_type: str
    is_active: bool = False

    @field_validator("param_type")
    @classmethod
    def _valid_type(cls, value: str) -> str:
        if value not in VALID_PARAM_TYPES:
            raise ValueError(f"param_type must be one of {VALID_PARAM_TYPES}")
        return value


class StrategyParameterRead(IDTimestampMixin, ORMModel):
    strategy_id: uuid.UUID
    version: int
    param_key: str
    param_value: object
    param_type: str
    is_active: bool
