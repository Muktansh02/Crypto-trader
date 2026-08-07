"""Shared enumerations backing native PostgreSQL ENUM columns.

Only architecturally *closed* sets (values fixed by ARCHITECTURE.md /
RISK_ENGINE.md, changing them is a design decision, not routine data entry)
are modeled as native Postgres enums here. Open-ended, operationally
extensible sets (exchange name, role name, risk rule type, alert condition,
candle interval) are plain indexed ``varchar`` columns instead, so adding a
new value is a data change, not a schema migration — see DATABASE.md §2 for
the full rationale table.
"""

from __future__ import annotations

import enum


class TradingMode(str, enum.Enum):
    """Execution target — same code path, different adapter (ADR-002)."""

    DEMO = "demo"
    FORWARD_TEST = "forward_test"
    LIVE = "live"


class WalletType(str, enum.Enum):
    """Only two wallet types exist; Forward-Test trades against the demo
    wallet's simulated capital rather than owning a separate ledger
    (ARCHITECTURE.md §13 — Forward-Test uses the same SimulatedExecutionAdapter
    as Demo, fed live data instead of historical)."""

    DEMO = "demo"
    LIVE = "live"


class OrderSide(str, enum.Enum):
    BUY = "buy"
    SELL = "sell"


class OrderType(str, enum.Enum):
    MARKET = "market"
    LIMIT = "limit"
    STOP_LOSS = "stop_loss"
    STOP_LIMIT = "stop_limit"
    TAKE_PROFIT = "take_profit"


class OrderStatus(str, enum.Enum):
    PENDING = "pending"
    OPEN = "open"
    PARTIALLY_FILLED = "partially_filled"
    FILLED = "filled"
    CANCELLED = "cancelled"
    REJECTED = "rejected"
    EXPIRED = "expired"


class PositionStatus(str, enum.Enum):
    OPEN = "open"
    CLOSED = "closed"


class StrategyStatus(str, enum.Enum):
    DRAFT = "draft"
    BACKTESTING = "backtesting"
    FORWARD_TESTING = "forward_testing"
    LIVE_ELIGIBLE = "live_eligible"
    LIVE = "live"
    DISABLED = "disabled"


class NotificationChannel(str, enum.Enum):
    EMAIL = "email"
    WEBHOOK = "webhook"
    PUSH = "push"
    IN_APP = "in_app"


class NotificationStatus(str, enum.Enum):
    PENDING = "pending"
    SENT = "sent"
    DELIVERED = "delivered"
    FAILED = "failed"


class TradingSessionStatus(str, enum.Enum):
    INITIALIZING = "initializing"
    RUNNING = "running"
    PAUSED = "paused"
    STOPPED = "stopped"
    ERROR = "error"


class ExecutionLogLevel(str, enum.Enum):
    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


class TestRunType(str, enum.Enum):
    """Backtests and Forward Tests share one physical table (`test_runs`):
    both replay/paper-run a strategy through the identical Decision Pipeline
    and Risk Engine per ADR-002, differing only in data source (historical vs
    live) and duration — see DECISIONS.md ADR-009."""

    BACKTEST = "backtest"
    FORWARD_TEST = "forward_test"


class TestRunStatus(str, enum.Enum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class AIAnalysisStance(str, enum.Enum):
    BULLISH = "bullish"
    BEARISH = "bearish"
    NEUTRAL = "neutral"
