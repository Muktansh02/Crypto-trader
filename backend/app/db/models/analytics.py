"""Backtests / Forward Tests (unified `test_runs`) and performance metrics.

See DECISIONS.md ADR-009: Backtests and Forward Tests share one physical
table distinguished by `run_type`, matching ADR-002 (both replay/paper-run a
strategy through the identical pipeline; only the data source and duration
differ). `PerformanceMetric` is likewise shared across a live `TradingSession`
or a `TestRun` so a strategy's paper and live performance are directly
comparable (ARCHITECTURE.md §15).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Integer, Numeric, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.models.base import Base, CreatedAtMixin, TimestampMixin, UUIDPKMixin
from app.db.models.enums import TestRunStatus, TestRunType

VALID_PERIODS = ("daily", "weekly", "monthly", "all_time", "custom")


class TestRun(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "test_runs"
    __table_args__ = (
        CheckConstraint(
            "final_equity IS NULL OR final_equity >= 0", name="final_equity_non_negative"
        ),
        CheckConstraint("initial_equity >= 0", name="initial_equity_non_negative"),
    )

    strategy_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("strategies.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    market_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("markets.id")
    )
    run_type: Mapped[TestRunType] = mapped_column(nullable=False, index=True)
    status: Mapped[TestRunStatus] = mapped_column(
        nullable=False, index=True, server_default=text(f"'{TestRunStatus.QUEUED.value}'")
    )
    config: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    started_at: Mapped[datetime | None]
    completed_at: Mapped[datetime | None]
    data_start_at: Mapped[datetime | None]
    data_end_at: Mapped[datetime | None]
    initial_equity: Mapped[float] = mapped_column(Numeric(28, 10), nullable=False, default=0)
    final_equity: Mapped[float | None] = mapped_column(Numeric(28, 10))
    error_message: Mapped[str | None] = mapped_column(Text)


class PerformanceMetric(UUIDPKMixin, CreatedAtMixin, Base):
    __tablename__ = "performance_metrics"
    __table_args__ = (
        CheckConstraint(f"period IN {VALID_PERIODS}", name="period_valid_value"),
        CheckConstraint(
            "num_nonnulls(trading_session_id, test_run_id) = 1",
            name="exactly_one_subject_reference",
        ),
        CheckConstraint("period_end >= period_start", name="period_end_gte_start"),
    )

    trading_session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("trading_sessions.id", ondelete="CASCADE"), index=True
    )
    test_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("test_runs.id", ondelete="CASCADE"), index=True
    )
    period: Mapped[str] = mapped_column(String(20), nullable=False)
    period_start: Mapped[datetime] = mapped_column(nullable=False)
    period_end: Mapped[datetime] = mapped_column(nullable=False)
    total_return: Mapped[float | None] = mapped_column(Numeric(18, 6))
    cagr: Mapped[float | None] = mapped_column(Numeric(18, 6))
    sharpe_ratio: Mapped[float | None] = mapped_column(Numeric(18, 6))
    sortino_ratio: Mapped[float | None] = mapped_column(Numeric(18, 6))
    max_drawdown_pct: Mapped[float | None] = mapped_column(Numeric(5, 2))
    win_rate: Mapped[float | None] = mapped_column(Numeric(5, 2))
    profit_factor: Mapped[float | None] = mapped_column(Numeric(18, 6))
    avg_trade_duration_seconds: Mapped[int | None] = mapped_column(Integer)
    exposure_time_pct: Mapped[float | None] = mapped_column(Numeric(5, 2))
