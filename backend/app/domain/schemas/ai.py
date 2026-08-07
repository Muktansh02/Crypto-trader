from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import Field

from app.db.models.enums import AIAnalysisStance
from app.domain.schemas.common import IDTimestampMixin, ORMModel


class ForecastResultCreate(ORMModel):
    market_id: uuid.UUID
    model_name: str = Field(min_length=1, max_length=100)
    model_version: str = Field(min_length=1, max_length=50)
    horizon: str = Field(min_length=1, max_length=10)
    predicted_at: datetime
    forecast_value: Decimal
    confidence_low: Decimal | None = None
    confidence_high: Decimal | None = None
    confidence_score: Decimal | None = Field(default=None, ge=0, le=1)


class ForecastResultRead(IDTimestampMixin, ORMModel):
    market_id: uuid.UUID
    model_name: str
    model_version: str
    horizon: str
    predicted_at: datetime
    forecast_value: Decimal
    confidence_low: Decimal | None
    confidence_high: Decimal | None
    confidence_score: Decimal | None


class AIAnalysisCreate(ORMModel):
    """`prompt_text`/`response_rationale` must already exclude credentials
    and PII by the time they reach here — enforced by the AI Advisory
    service, not this schema (SECURITY.md §9)."""

    strategy_id: uuid.UUID | None = None
    market_id: uuid.UUID | None = None
    prompt_hash: str = Field(min_length=1, max_length=64)
    prompt_text: str = Field(min_length=1)
    response_stance: AIAnalysisStance
    response_confidence: Decimal = Field(ge=0, le=1)
    response_rationale: str = Field(min_length=1)
    model_version: str = Field(min_length=1, max_length=50)
    requested_at: datetime
    latency_ms: int = Field(ge=0)


class AIAnalysisRead(IDTimestampMixin, ORMModel):
    strategy_id: uuid.UUID | None
    market_id: uuid.UUID | None
    prompt_hash: str
    response_stance: AIAnalysisStance
    response_confidence: Decimal
    response_rationale: str
    model_version: str
    requested_at: datetime
    latency_ms: int
