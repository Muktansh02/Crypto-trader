"""Request/response schemas for the centralized Settings module."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from app.schemas.common import ORMModel


class UserSettingsResponse(ORMModel):
    notification_preferences: dict[str, Any]
    dashboard_preferences: dict[str, Any]
    trading_settings: dict[str, Any]
    risk_settings: dict[str, Any]
    ai_preferences: dict[str, Any]
    forecasting_settings: dict[str, Any]


class UserSettingsUpdateRequest(BaseModel):
    notification_preferences: dict[str, Any] | None = None
    dashboard_preferences: dict[str, Any] | None = None
    trading_settings: dict[str, Any] | None = None
    risk_settings: dict[str, Any] | None = None
    ai_preferences: dict[str, Any] | None = None
    forecasting_settings: dict[str, Any] | None = None
