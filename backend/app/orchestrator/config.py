"""`BotConfig`: server-side-validated configuration for one orchestrator
instance. Never trust a frontend-supplied value without validation here —
range/type checks run on every construction (pydantic), not just at the
API boundary.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.strategies.market_types import Timeframe

_MAX_MARKETS_DEFAULT_LIMIT = 5  # conservative default universe size per task spec


class MarketConfig(BaseModel):
    model_config = {"frozen": True}

    market: str
    timeframes: tuple[Timeframe, ...] = (Timeframe.H1,)
    enabled: bool = True
    min_liquidity_volume: float = Field(default=0.0, ge=0)
    max_spread_pct: float = Field(default=0.5, gt=0)

    @field_validator("timeframes")
    @classmethod
    def _at_least_one_timeframe(cls, v: tuple[Timeframe, ...]) -> tuple[Timeframe, ...]:
        if not v:
            raise ValueError("at least one timeframe is required")
        return v


class BotConfig(BaseModel):
    model_config = {"frozen": True}

    bot_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str = Field(min_length=1, max_length=200)
    demo_account_id: uuid.UUID
    experiment_id: str | None = None

    markets: tuple[MarketConfig, ...] = Field(min_length=1)
    strategy_ids: tuple[str, ...] = Field(min_length=1)

    poll_interval_seconds: float = Field(default=30.0, ge=5.0, le=3600.0)
    position_monitor_interval_seconds: float = Field(default=15.0, ge=5.0, le=600.0)
    reconciliation_interval_seconds: float = Field(default=300.0, ge=30.0, le=3600.0)

    use_forecast: bool = True
    use_ai_advisory: bool = True

    max_trades_per_day: int = Field(default=20, ge=0, le=1000)
    cooldown_seconds_after_exit: float = Field(default=300.0, ge=0.0, le=86400.0)
    max_consecutive_errors_before_halt: int = Field(default=5, ge=1, le=100)

    created_at: datetime = Field(default_factory=lambda: datetime.now())
    created_by: str = "system"

    @field_validator("markets")
    @classmethod
    def _bounded_market_universe(cls, v: tuple[MarketConfig, ...]) -> tuple[MarketConfig, ...]:
        enabled = [m for m in v if m.enabled]
        if len(enabled) > _MAX_MARKETS_DEFAULT_LIMIT:
            raise ValueError(
                f"more than {_MAX_MARKETS_DEFAULT_LIMIT} enabled markets requested "
                f"({len(enabled)}) — the default configuration must stay conservative; "
                "raise _MAX_MARKETS_DEFAULT_LIMIT deliberately, don't just add markets"
            )
        return v

    @field_validator("strategy_ids")
    @classmethod
    def _known_strategy_ids(cls, v: tuple[str, ...]) -> tuple[str, ...]:
        from app.strategies.registry import default_registry

        known = default_registry().all_ids()
        unknown = [s for s in v if s not in known]
        if unknown:
            raise ValueError(f"unknown strategy_id(s): {unknown} — known: {sorted(known)}")
        return v

    def enabled_markets(self) -> tuple[MarketConfig, ...]:
        return tuple(m for m in self.markets if m.enabled)
