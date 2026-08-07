"""Strategy definitions and their versioned parameter sets."""

from __future__ import annotations

import uuid

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import Base, TimestampMixin, UUIDPKMixin
from app.db.models.enums import StrategyStatus

VALID_PARAM_TYPES = ("string", "int", "float", "bool", "json")


class Strategy(UUIDPKMixin, TimestampMixin, Base):
    """A strategy definition, maps to an `IStrategy` implementation
    (ARCHITECTURE.md §7). Owned by a user; parameters/config are versioned
    separately in `StrategyParameter` so tuning history is preserved.
    """

    __tablename__ = "strategies"
    __table_args__ = (
        UniqueConstraint("owner_id", "name", name="uq_strategies_owner_name"),
        CheckConstraint(
            "advisory_weight >= 0 AND advisory_weight <= 1", name="advisory_weight_valid_range"
        ),
    )

    owner_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    strategy_type: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[StrategyStatus] = mapped_column(
        nullable=False, index=True, server_default=text(f"'{StrategyStatus.DRAFT.value}'")
    )
    advisory_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    advisory_weight: Mapped[float] = mapped_column(Numeric(4, 3), nullable=False, default=0)

    parameters: Mapped[list[StrategyParameter]] = relationship(
        back_populates="strategy", cascade="all, delete-orphan"
    )


class StrategyParameter(UUIDPKMixin, TimestampMixin, Base):
    """A single versioned parameter key/value belonging to a strategy.

    Normalized (one row per parameter) rather than one `jsonb` config blob,
    so individual parameters are queryable/indexable and per-parameter
    change history is preserved across versions — DECISIONS.md ADR-012.
    """

    __tablename__ = "strategy_parameters"
    __table_args__ = (
        UniqueConstraint(
            "strategy_id",
            "version",
            "param_key",
            name="uq_strategy_parameters_strategy_version_key",
        ),
        CheckConstraint(f"param_type IN {VALID_PARAM_TYPES}", name="param_type_valid_value"),
    )

    strategy_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("strategies.id", ondelete="CASCADE"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    param_key: Mapped[str] = mapped_column(String(100), nullable=False)
    param_value: Mapped[dict] = mapped_column(JSONB, nullable=False)
    param_type: Mapped[str] = mapped_column(String(20), nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false"), index=True
    )

    strategy: Mapped[Strategy] = relationship(back_populates="parameters")
