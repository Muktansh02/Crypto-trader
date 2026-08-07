"""Trading sessions (a strategy actively running in a mode) and their
granular execution logs.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import ForeignKey, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import Base, CreatedAtMixin, TimestampMixin, UUIDPKMixin
from app.db.models.enums import ExecutionLogLevel, TradingMode, TradingSessionStatus


class TradingSession(UUIDPKMixin, TimestampMixin, Base):
    """One run of a strategy against an exchange account in a given mode —
    the parent context `Order`/`ExecutionLog`/`PerformanceMetric` rows
    attach to for a live/demo/forward-test run.
    """

    __tablename__ = "trading_sessions"

    strategy_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("strategies.id"), nullable=False, index=True
    )
    exchange_account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("exchange_accounts.id"), nullable=False, index=True
    )
    mode: Mapped[TradingMode] = mapped_column(nullable=False, index=True)
    status: Mapped[TradingSessionStatus] = mapped_column(
        nullable=False,
        index=True,
        server_default=text(f"'{TradingSessionStatus.INITIALIZING.value}'"),
    )
    started_at: Mapped[datetime | None]
    stopped_at: Mapped[datetime | None]
    last_heartbeat_at: Mapped[datetime | None]

    execution_logs: Mapped[list[ExecutionLog]] = relationship(
        back_populates="trading_session", cascade="all, delete-orphan"
    )


class ExecutionLog(UUIDPKMixin, CreatedAtMixin, Base):
    """Append-only, granular Execution Engine (OMS) log — submission
    attempts, retries, reconciliation events, and errors (ARCHITECTURE.md
    §11). Distinct from `AuditLog`, which covers non-trading admin actions.
    """

    __tablename__ = "execution_logs"

    trading_session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("trading_sessions.id", ondelete="CASCADE"), index=True
    )
    order_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("orders.id"), index=True
    )
    level: Mapped[ExecutionLogLevel] = mapped_column(
        nullable=False, index=True, server_default=text(f"'{ExecutionLogLevel.INFO.value}'")
    )
    action: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    context: Mapped[dict | None] = mapped_column(JSONB)

    trading_session: Mapped[TradingSession | None] = relationship(back_populates="execution_logs")
