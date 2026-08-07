from __future__ import annotations

from pydantic import Field

from app.domain.schemas.common import IDTimestampMixin, ORMModel


class SystemSettingCreate(ORMModel):
    key: str = Field(min_length=1, max_length=150)
    value: object
    description: str | None = None
    is_secret: bool = False


class SystemSettingRead(IDTimestampMixin, ORMModel):
    key: str
    value: object
    description: str | None
    is_secret: bool


class FeatureFlagCreate(ORMModel):
    key: str = Field(min_length=1, max_length=150)
    is_enabled: bool = False
    description: str | None = None
    rollout_pct: int = Field(default=100, ge=0, le=100)


class FeatureFlagRead(IDTimestampMixin, ORMModel):
    key: str
    is_enabled: bool
    description: str | None
    rollout_pct: int
