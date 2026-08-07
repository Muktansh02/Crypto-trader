"""Risk profiles (per strategy + mode limits) and individual risk rules.

See RISK_ENGINE.md for the full specification this schema backs.
"""

from __future__ import annotations

import uuid

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Numeric,
    SmallInteger,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import Base, TimestampMixin, UUIDPKMixin
from app.db.models.enums import TradingMode

VALID_RISK_ACTIONS = ("veto", "downsize", "alert")
VALID_COMPARISON_OPERATORS = ("<", "<=", ">", ">=", "==")


class RiskProfile(UUIDPKMixin, TimestampMixin, Base):
    """Aggregate risk limits for one strategy, in one mode (RISK_ENGINE.md
    §2-§4). Live limits are enforced (at the application layer, per
    RISK_ENGINE.md §7) to never be looser than the Forward-Test limits that
    validated the strategy.
    """

    __tablename__ = "risk_profiles"
    __table_args__ = (
        UniqueConstraint("strategy_id", "mode", name="uq_risk_profiles_strategy_mode"),
        CheckConstraint(
            "max_position_pct > 0 AND max_position_pct <= 100", name="max_position_pct_valid_range"
        ),
        CheckConstraint(
            "max_asset_exposure_pct > 0 AND max_asset_exposure_pct <= 100",
            name="max_asset_exposure_pct_valid_range",
        ),
        CheckConstraint(
            "max_strategy_exposure_pct > 0 AND max_strategy_exposure_pct <= 100",
            name="max_strategy_exposure_pct_valid_range",
        ),
        CheckConstraint(
            "max_portfolio_exposure_pct > 0 AND max_portfolio_exposure_pct <= 100",
            name="max_portfolio_exposure_pct_valid_range",
        ),
        CheckConstraint(
            "max_daily_loss_pct > 0 AND max_daily_loss_pct <= 100",
            name="max_daily_loss_pct_valid_range",
        ),
        CheckConstraint(
            "max_drawdown_pct > 0 AND max_drawdown_pct <= 100", name="max_drawdown_pct_valid_range"
        ),
    )

    strategy_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("strategies.id", ondelete="CASCADE"), nullable=False
    )
    mode: Mapped[TradingMode] = mapped_column(nullable=False)
    max_position_pct: Mapped[float] = mapped_column(Numeric(5, 2), nullable=False)
    max_asset_exposure_pct: Mapped[float] = mapped_column(Numeric(5, 2), nullable=False)
    max_strategy_exposure_pct: Mapped[float] = mapped_column(Numeric(5, 2), nullable=False)
    max_portfolio_exposure_pct: Mapped[float] = mapped_column(Numeric(5, 2), nullable=False)
    max_daily_loss_pct: Mapped[float] = mapped_column(Numeric(5, 2), nullable=False)
    max_drawdown_pct: Mapped[float] = mapped_column(Numeric(5, 2), nullable=False)
    default_stop_loss_pct: Mapped[float | None] = mapped_column(Numeric(5, 2))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))

    rules: Mapped[list[RiskRule]] = relationship(
        back_populates="risk_profile", cascade="all, delete-orphan"
    )


class RiskRule(UUIDPKMixin, TimestampMixin, Base):
    """An individual, independently toggleable risk rule under a profile.

    `rule_type` is an indexed `varchar`, not a native enum — RISK_ENGINE.md
    explicitly anticipates new rule types (circuit breakers, trailing-stop
    variants) being added as the engine matures; that must be a data change,
    not a migration.
    """

    __tablename__ = "risk_rules"
    __table_args__ = (
        CheckConstraint(f"action IN {VALID_RISK_ACTIONS}", name="action_valid_value"),
        CheckConstraint(
            f"comparison_operator IS NULL OR comparison_operator IN {VALID_COMPARISON_OPERATORS}",
            name="comparison_operator_valid_value",
        ),
    )

    risk_profile_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("risk_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    rule_type: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    threshold_value: Mapped[float | None] = mapped_column(Numeric(28, 10))
    comparison_operator: Mapped[str | None] = mapped_column(String(2))
    action: Mapped[str] = mapped_column(String(20), nullable=False)
    priority: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default=text("100"))
    is_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true"), index=True
    )

    risk_profile: Mapped[RiskProfile] = relationship(back_populates="rules")
