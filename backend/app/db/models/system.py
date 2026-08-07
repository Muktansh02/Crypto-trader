"""Global, operator-controlled configuration: system settings and feature flags."""

from __future__ import annotations

from sqlalchemy import Boolean, CheckConstraint, SmallInteger, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.models.base import Base, TimestampMixin, UUIDPKMixin


class SystemSetting(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "system_settings"

    key: Mapped[str] = mapped_column(String(150), unique=True, nullable=False, index=True)
    value: Mapped[dict] = mapped_column(JSONB, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    is_secret: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))


class FeatureFlag(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "feature_flags"
    __table_args__ = (
        CheckConstraint("rollout_pct >= 0 AND rollout_pct <= 100", name="rollout_pct_valid_range"),
    )

    key: Mapped[str] = mapped_column(String(150), unique=True, nullable=False, index=True)
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    description: Mapped[str | None] = mapped_column(Text)
    rollout_pct: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default=text("100")
    )
