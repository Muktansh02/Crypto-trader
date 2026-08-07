from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import Field

from app.db.models.enums import ExecutionLogLevel, TradingMode, TradingSessionStatus
from app.domain.schemas.common import IDCreatedAtMixin, IDTimestampMixin, ORMModel


class TradingSessionCreate(ORMModel):
    strategy_id: uuid.UUID
    exchange_account_id: uuid.UUID
    mode: TradingMode


class TradingSessionRead(IDTimestampMixin, ORMModel):
    strategy_id: uuid.UUID
    exchange_account_id: uuid.UUID
    mode: TradingMode
    status: TradingSessionStatus
    started_at: datetime | None
    stopped_at: datetime | None
    last_heartbeat_at: datetime | None


class ExecutionLogCreate(ORMModel):
    trading_session_id: uuid.UUID | None = None
    order_id: uuid.UUID | None = None
    level: ExecutionLogLevel = ExecutionLogLevel.INFO
    action: str = Field(min_length=1, max_length=100)
    message: str = Field(min_length=1)
    context: dict | None = None


class ExecutionLogRead(IDCreatedAtMixin, ORMModel):
    trading_session_id: uuid.UUID | None
    order_id: uuid.UUID | None
    level: ExecutionLogLevel
    action: str
    message: str
    context: dict | None
