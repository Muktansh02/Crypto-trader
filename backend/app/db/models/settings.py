"""Centralized user settings — one row per user, grouped by concern."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import ForeignKey
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import JSON

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

_JSONType = JSON().with_variant(JSONB(), "postgresql")


class UserSettings(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "user_settings"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False
    )

    notification_preferences: Mapped[dict[str, Any]] = mapped_column(
        _JSONType, default=dict, server_default="{}"
    )
    dashboard_preferences: Mapped[dict[str, Any]] = mapped_column(
        _JSONType, default=dict, server_default="{}"
    )
    trading_settings: Mapped[dict[str, Any]] = mapped_column(
        _JSONType, default=dict, server_default="{}"
    )
    risk_settings: Mapped[dict[str, Any]] = mapped_column(
        _JSONType, default=dict, server_default="{}"
    )
    ai_preferences: Mapped[dict[str, Any]] = mapped_column(
        _JSONType, default=dict, server_default="{}"
    )
    forecasting_settings: Mapped[dict[str, Any]] = mapped_column(
        _JSONType, default=dict, server_default="{}"
    )
