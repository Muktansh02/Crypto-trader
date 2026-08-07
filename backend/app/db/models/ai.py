"""Forecasting model outputs and Claude AI advisory analyses.

Kept as two distinct tables: `forecast_results` are quantitative model
predictions (ARCHITECTURE.md §8), `ai_analyses` are qualitative Claude
opinions (ARCHITECTURE.md §9.4). Both are inputs to the Decision Pipeline
but have unrelated shapes and lifecycles.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.models.base import Base, TimestampMixin, UUIDPKMixin
from app.db.models.enums import AIAnalysisStance


class ForecastResult(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "forecast_results"
    __table_args__ = (
        CheckConstraint(
            "confidence_score IS NULL OR (confidence_score >= 0 AND confidence_score <= 1)",
            name="confidence_score_valid_range",
        ),
    )

    market_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("markets.id"), nullable=False, index=True
    )
    model_name: Mapped[str] = mapped_column(String(100), nullable=False)
    model_version: Mapped[str] = mapped_column(String(50), nullable=False)
    horizon: Mapped[str] = mapped_column(String(10), nullable=False)
    predicted_at: Mapped[datetime] = mapped_column(nullable=False, index=True)
    forecast_value: Mapped[float] = mapped_column(Numeric(28, 10), nullable=False)
    confidence_low: Mapped[float | None] = mapped_column(Numeric(28, 10))
    confidence_high: Mapped[float | None] = mapped_column(Numeric(28, 10))
    confidence_score: Mapped[float | None] = mapped_column(Numeric(5, 4))


class AIAnalysis(UUIDPKMixin, TimestampMixin, Base):
    """A structured, persisted Claude `AdvisoryOpinion` (ARCHITECTURE.md §9.4).

    `prompt_text`/`response_rationale` are retained for auditability
    (SECURITY.md §9 — prompts must exclude credentials/PII by construction,
    enforced at the calling layer, not here).
    """

    __tablename__ = "ai_analyses"
    __table_args__ = (
        CheckConstraint(
            "response_confidence >= 0 AND response_confidence <= 1",
            name="response_confidence_valid_range",
        ),
        CheckConstraint("latency_ms >= 0", name="latency_ms_non_negative"),
    )

    strategy_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("strategies.id"), index=True
    )
    market_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("markets.id")
    )
    prompt_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    prompt_text: Mapped[str] = mapped_column(Text, nullable=False)
    response_stance: Mapped[AIAnalysisStance] = mapped_column(nullable=False)
    response_confidence: Mapped[float] = mapped_column(Numeric(5, 4), nullable=False)
    response_rationale: Mapped[str] = mapped_column(Text, nullable=False)
    model_version: Mapped[str] = mapped_column(String(50), nullable=False)
    requested_at: Mapped[datetime] = mapped_column(nullable=False, index=True)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
