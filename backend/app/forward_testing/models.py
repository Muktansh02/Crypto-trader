"""Domain types for Phase 11 (Forward Testing / Paper Trading).

`ForwardTestSessionConfig` is server-side validated on every construction
(pydantic), mirroring `app.orchestrator.config.BotConfig`'s pattern — a
caller cannot bypass range/type checks via the API. It structurally cannot
express a live-trading configuration: there is no field that selects a
live execution mode, and `mode` is a fixed `Literal["demo"]` that rejects
anything else at construction time (task spec "CRITICAL SAFETY TEST:
Attempt to configure forward test as live -> Expected: REJECTED").
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.strategies.market_types import Timeframe

_MAX_MARKETS_DEFAULT_LIMIT = 10


class ForwardTestSessionStatus(str, Enum):
    """Task spec "SESSION STATES" — a session-level state machine, distinct
    from (but conceptually similar to) `app.orchestrator.state.BotState`."""

    CREATED = "CREATED"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    STOPPED = "STOPPED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    HALTED = "HALTED"


_VALID_SESSION_TRANSITIONS: dict[ForwardTestSessionStatus, frozenset[ForwardTestSessionStatus]] = {
    ForwardTestSessionStatus.CREATED: frozenset(
        {ForwardTestSessionStatus.RUNNING, ForwardTestSessionStatus.FAILED}
    ),
    ForwardTestSessionStatus.RUNNING: frozenset(
        {
            ForwardTestSessionStatus.PAUSED,
            ForwardTestSessionStatus.STOPPED,
            ForwardTestSessionStatus.COMPLETED,
            ForwardTestSessionStatus.FAILED,
            ForwardTestSessionStatus.HALTED,
        }
    ),
    ForwardTestSessionStatus.PAUSED: frozenset(
        {
            ForwardTestSessionStatus.RUNNING,
            ForwardTestSessionStatus.STOPPED,
            ForwardTestSessionStatus.HALTED,
            ForwardTestSessionStatus.FAILED,
        }
    ),
    ForwardTestSessionStatus.HALTED: frozenset(
        {ForwardTestSessionStatus.STOPPED, ForwardTestSessionStatus.FAILED}
    ),
    ForwardTestSessionStatus.STOPPED: frozenset(set()),
    ForwardTestSessionStatus.COMPLETED: frozenset(set()),
    ForwardTestSessionStatus.FAILED: frozenset(set()),
}


class InvalidSessionTransition(RuntimeError):
    pass


def can_transition(current: ForwardTestSessionStatus, target: ForwardTestSessionStatus) -> bool:
    return target in _VALID_SESSION_TRANSITIONS.get(current, frozenset())


def transition(
    current: ForwardTestSessionStatus, target: ForwardTestSessionStatus
) -> ForwardTestSessionStatus:
    if not can_transition(current, target):
        raise InvalidSessionTransition(f"cannot transition {current.value} -> {target.value}")
    return target


class ForwardTestOutcome(str, Enum):
    """Every outcome a forward-test evaluation cycle can terminate in —
    task spec "NON-TRADE OUTCOMES" plus the executed/failed cases. Maps
    from `app.decision_pipeline.models.DecisionOutcome` where the cycle
    reaches the pipeline, plus forward-testing-specific pre-checks that
    short-circuit before the pipeline is ever called."""

    NO_TRADE = "NO_TRADE"
    HOLD = "HOLD"
    RISK_REJECT = "RISK_REJECT"
    RISK_APPROVED_EXECUTED = "RISK_APPROVED_EXECUTED"
    RISK_REDUCED_EXECUTED = "RISK_REDUCED_EXECUTED"
    EXECUTION_FAILED = "EXECUTION_FAILED"
    STALE_MARKET_DATA = "STALE_MARKET_DATA"
    INSUFFICIENT_CONFIDENCE = "INSUFFICIENT_CONFIDENCE"
    LLM_UNAVAILABLE = "LLM_UNAVAILABLE"
    FORECAST_UNAVAILABLE = "FORECAST_UNAVAILABLE"
    MARKET_DATA_UNAVAILABLE = "MARKET_DATA_UNAVAILABLE"
    DATABASE_UNAVAILABLE = "DATABASE_UNAVAILABLE"
    RISK_ENGINE_UNAVAILABLE = "RISK_ENGINE_UNAVAILABLE"
    DUPLICATE_SUPPRESSED = "DUPLICATE_SUPPRESSED"


EXECUTED_OUTCOMES = frozenset(
    {ForwardTestOutcome.RISK_APPROVED_EXECUTED, ForwardTestOutcome.RISK_REDUCED_EXECUTED}
)


class ReconciliationStatus(str, Enum):
    NORMAL = "NORMAL"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


class DriftState(str, Enum):
    NORMAL = "NORMAL"
    WATCH = "WATCH"
    DEGRADED = "DEGRADED"
    HALTED = "HALTED"


class AlertSeverity(str, Enum):
    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


class MarketDataEventType(str, Enum):
    GAP = "GAP"
    STALE = "STALE"
    RECONNECT = "RECONNECT"
    DISCONNECT = "DISCONNECT"


class DriftThresholds(BaseModel):
    """Configurable, documented thresholds (task spec "Make thresholds
    configurable" / "Do not define arbitrary thresholds without
    documenting them") — see docs/forward-testing.md §"Drift & Divergence
    Thresholds" for the rationale behind each default."""

    model_config = {"frozen": True}

    # Rolling win-rate drop (percentage points) vs. the session's own
    # first-N-trade baseline before WATCH/DEGRADED is flagged.
    win_rate_drop_watch_pp: float = Field(default=15.0, ge=0)
    win_rate_drop_degraded_pp: float = Field(default=30.0, ge=0)
    # Consecutive-loss-streak length before WATCH/DEGRADED.
    consecutive_losses_watch: int = Field(default=5, ge=1)
    consecutive_losses_degraded: int = Field(default=10, ge=1)
    # Drawdown (% of starting capital) before WATCH/DEGRADED/HALTED.
    drawdown_watch_pct: float = Field(default=10.0, ge=0)
    drawdown_degraded_pct: float = Field(default=20.0, ge=0)
    drawdown_halted_pct: float = Field(default=35.0, ge=0)
    # Backtest-vs-forward Sharpe divergence (absolute difference) before
    # BACKTEST_FORWARD_DIVERGENCE is flagged.
    sharpe_divergence_threshold: float = Field(default=1.0, ge=0)
    minimum_sample_size: int = Field(default=20, ge=1)


class MarketDataFreshnessConfig(BaseModel):
    model_config = {"frozen": True}

    max_staleness_seconds: float = Field(default=180.0, ge=1.0)


class LLMCostControlConfig(BaseModel):
    """Task spec "LLM COST CONTROL" — reuses
    `app.ai_advisory.config.LLMAdvisoryConfig`'s own budget/rate-limit
    machinery (already built, not duplicated); this only lets a session
    override the two per-session-relevant caps without touching global
    LLM config."""

    model_config = {"frozen": True}

    max_calls_per_hour: int = Field(default=60, ge=1, le=1000)
    max_calls_per_day: int = Field(default=500, ge=1, le=10000)


class ForwardTestSessionConfig(BaseModel):
    """Server-side-validated configuration for one forward-test session.
    Immutable once constructed; a full JSON snapshot of this object (plus
    git commit + resolved strategy/forecast/LLM/risk versions) is persisted
    verbatim to `ForwardTestSession.config_snapshot` the moment the session
    first starts, and never mutated afterward — task spec "EXPERIMENT
    IMMUTABILITY" / "CONFIGURATION SNAPSHOT"."""

    model_config = {"frozen": True}

    mode: Literal["demo"] = "demo"

    name: str = Field(min_length=1, max_length=200)
    demo_account_id: uuid.UUID | None = None
    starting_capital: float = Field(default=100_000.0, gt=0)

    markets: tuple[str, ...] = Field(min_length=1)
    timeframes: tuple[Timeframe, ...] = Field(default=(Timeframe.H1,), min_length=1)
    strategy_ids: tuple[str, ...] = Field(min_length=1)

    use_forecast: bool = True
    forecast_model_id: str | None = None
    use_ai_advisory: bool = False
    llm_model: str | None = None
    llm_prompt_version: str = "v1"
    llm_cost_control: LLMCostControlConfig = Field(default_factory=LLMCostControlConfig)

    risk_profile: Literal["conservative", "balanced", "aggressive"] = "conservative"

    poll_interval_seconds: float = Field(default=30.0, ge=5.0, le=3600.0)
    position_monitor_interval_seconds: float = Field(default=15.0, ge=5.0, le=600.0)
    reconciliation_interval_seconds: float = Field(default=300.0, ge=30.0, le=3600.0)
    metrics_refresh_interval_seconds: float = Field(default=300.0, ge=30.0, le=3600.0)

    max_trades_per_day: int = Field(default=20, ge=0, le=1000)
    cooldown_seconds_after_exit: float = Field(default=300.0, ge=0.0, le=86400.0)
    max_consecutive_errors_before_halt: int = Field(default=5, ge=1, le=100)

    market_data_freshness: MarketDataFreshnessConfig = Field(
        default_factory=MarketDataFreshnessConfig
    )
    drift_thresholds: DriftThresholds = Field(default_factory=DriftThresholds)

    baseline_backtest_id: uuid.UUID | None = None
    experiment_id: str | None = None

    created_at: datetime = Field(default_factory=datetime.now)
    created_by: str = "system"

    @field_validator("markets")
    @classmethod
    def _bounded_markets(cls, v: tuple[str, ...]) -> tuple[str, ...]:
        if len(v) > _MAX_MARKETS_DEFAULT_LIMIT:
            raise ValueError(
                f"more than {_MAX_MARKETS_DEFAULT_LIMIT} markets requested ({len(v)}) — "
                "keep forward-test sessions conservative by default"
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
