from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import Field, model_validator

from app.db.models.analytics import VALID_PERIODS
from app.db.models.enums import TestRunStatus, TestRunType
from app.domain.schemas.common import IDCreatedAtMixin, IDTimestampMixin, ORMModel


class TestRunCreate(ORMModel):
    strategy_id: uuid.UUID
    market_id: uuid.UUID | None = None
    run_type: TestRunType
    config: dict = Field(default_factory=dict)
    data_start_at: datetime | None = None
    data_end_at: datetime | None = None
    initial_equity: Decimal = Field(default=Decimal(0), ge=0)

    @model_validator(mode="after")
    def _validate(self) -> TestRunCreate:
        if self.run_type == TestRunType.BACKTEST and (
            self.data_start_at is None or self.data_end_at is None
        ):
            raise ValueError("backtest runs require data_start_at and data_end_at")
        return self


class TestRunRead(IDTimestampMixin, ORMModel):
    strategy_id: uuid.UUID
    market_id: uuid.UUID | None
    run_type: TestRunType
    status: TestRunStatus
    config: dict
    started_at: datetime | None
    completed_at: datetime | None
    data_start_at: datetime | None
    data_end_at: datetime | None
    initial_equity: Decimal
    final_equity: Decimal | None
    error_message: str | None


class PerformanceMetricCreate(ORMModel):
    trading_session_id: uuid.UUID | None = None
    test_run_id: uuid.UUID | None = None
    period: str
    period_start: datetime
    period_end: datetime
    total_return: Decimal | None = None
    cagr: Decimal | None = None
    sharpe_ratio: Decimal | None = None
    sortino_ratio: Decimal | None = None
    max_drawdown_pct: Decimal | None = None
    win_rate: Decimal | None = None
    profit_factor: Decimal | None = None
    avg_trade_duration_seconds: int | None = None
    exposure_time_pct: Decimal | None = None

    @model_validator(mode="after")
    def _validate(self) -> PerformanceMetricCreate:
        if self.period not in VALID_PERIODS:
            raise ValueError(f"period must be one of {VALID_PERIODS}")
        if (self.trading_session_id is None) == (self.test_run_id is None):
            raise ValueError("exactly one of trading_session_id or test_run_id must be set")
        if self.period_end < self.period_start:
            raise ValueError("period_end must be >= period_start")
        return self


class PerformanceMetricRead(IDCreatedAtMixin, ORMModel):
    trading_session_id: uuid.UUID | None
    test_run_id: uuid.UUID | None
    period: str
    period_start: datetime
    period_end: datetime
    total_return: Decimal | None
    cagr: Decimal | None
    sharpe_ratio: Decimal | None
    sortino_ratio: Decimal | None
    max_drawdown_pct: Decimal | None
    win_rate: Decimal | None
    profit_factor: Decimal | None
    avg_trade_duration_seconds: int | None
    exposure_time_pct: Decimal | None
