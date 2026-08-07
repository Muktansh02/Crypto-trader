"""`IStrategy` interface + `StrategySignal` model — the integration boundary
future strategy implementations (repo ROADMAP.md Phase 4) will plug into.

Per ARCHITECTURE.md §7 and the task spec: strategies must NOT access the
database directly, place orders directly, access an exchange directly, or
bypass risk management. They only ever emit `StrategySignal`s, consumed by
whatever sits downstream (today: a human placing a manual demo order, or the
Backtest/Replay runner calling a strategy per bar; eventually: the Decision
Pipeline, repo Phase 10).
"""

from __future__ import annotations

import datetime as dt
from abc import ABC, abstractmethod
from decimal import Decimal
from enum import Enum
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.domain.market import Candle
from app.domain.trading import new_id, utcnow


class SignalAction(str, Enum):
    BUY = "buy"
    SELL = "sell"
    HOLD = "hold"
    CLOSE = "close"


class StrategySignal(BaseModel):
    """Standardized signal object (task spec §"Signal Model"). Immutable —
    one signal is emitted, recorded, and never mutated."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    signal_id: str = Field(default_factory=new_id)
    strategy_id: str
    symbol: str
    action: SignalAction
    confidence: Decimal = Decimal("0.5")
    timestamp: dt.datetime = Field(default_factory=utcnow)
    features_used: dict = Field(default_factory=dict)
    reason: str = ""

    @field_validator("confidence")
    @classmethod
    def _confidence_bounds(cls, v: Decimal) -> Decimal:
        if not (Decimal(0) <= v <= Decimal(1)):
            raise ValueError("confidence must be between 0 and 1")
        return v


class MarketDataWindow(Protocol):
    """What a strategy is handed at each evaluation step — a bounded,
    point-in-time view, never full-series indexing (no look-ahead by
    construction; see app/backtesting/replay.py)."""

    symbol: str
    as_of: dt.datetime
    candles: list[Candle]  # oldest-first, all with open_time <= as_of


class IStrategy(ABC):
    """Strategy contract. No concrete subclass exists in this phase — see
    module docstring. A future implementation must not import from `api/`,
    `repositories/`/`db/`, or `exchanges/`."""

    strategy_id: str

    @abstractmethod
    def initialize(self, config: dict) -> None: ...

    @abstractmethod
    def on_market_data(self, window: MarketDataWindow) -> None: ...

    @abstractmethod
    def generate_signal(self, window: MarketDataWindow) -> StrategySignal | None: ...

    @abstractmethod
    def on_order_update(self, order) -> None: ...

    @abstractmethod
    def on_position_update(self, position) -> None: ...

    @abstractmethod
    def shutdown(self) -> None: ...
