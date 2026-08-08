"""Mutable, thread-safe Risk Engine state: capital reservation ledger, loss /
drawdown / exposure tracking, order-frequency and cooldown bookkeeping,
circuit breakers, and the emergency stop / kill switch.

Scope note: the platform has no Portfolio Service yet (`ROADMAP.md` Phase 13)
and no database (Phase 1), so this module is a minimal, **risk-owned**
in-memory ledger -- just enough state for the Risk Engine to gate decisions
correctly and safely. It is not a general-purpose portfolio/position store
and should not be extended into one; when Phase 13 lands, the Risk Engine
should read authoritative exposure/PnL from the real Portfolio Service
instead of this module's bookkeeping (see docs/risk-engine.md Sec 0).

All mutation happens under a single `threading.Lock` per `RiskEngineState`
instance so concurrent evaluations (see CLAUDE.md's task 'Concurrency
Testing') cannot double-spend capital or race past a limit -- see
`CapitalLedger.try_reserve` and `tests/unit/test_risk_capital_concurrency.py`.
"""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from app.domain.risk import (
    CircuitBreakerEvent,
    CircuitBreakerState,
    CircuitBreakerType,
    EmergencyStopEvent,
)

_EPSILON = 1e-9


class CapitalLedger:
    """Thread-safe capital reservation ledger.

    `try_reserve` is the single atomic operation preventing two concurrent
    proposals from both being approved against the same available capital
    (RISK_ENGINE.md/task 'Capital Reservation'). It either reserves the full
    amount or reserves nothing -- there is no partial/racy reservation.
    """

    def __init__(self, total_capital: float) -> None:
        if total_capital < 0:
            raise ValueError("total_capital must be >= 0")
        self._total = total_capital
        self._reserved: dict[str, float] = {}
        self._lock = threading.Lock()

    @property
    def total(self) -> float:
        with self._lock:
            return self._total

    def set_total(self, total_capital: float) -> None:
        if total_capital < 0:
            raise ValueError("total_capital must be >= 0")
        with self._lock:
            self._total = total_capital

    def reserved(self) -> float:
        with self._lock:
            return sum(self._reserved.values())

    def available(self) -> float:
        with self._lock:
            return max(0.0, self._total - sum(self._reserved.values()))

    def try_reserve(self, amount: float) -> str | None:
        """Attempt to atomically reserve `amount`. Returns a reservation id
        on success, or None if insufficient capital is available -- callers
        must treat None as a hard rejection, never retry with a smaller
        silently-guessed amount without re-running the sizing pipeline."""
        if amount < 0:
            raise ValueError("amount must be >= 0")
        if amount == 0:
            return None
        with self._lock:
            currently_reserved = sum(self._reserved.values())
            if currently_reserved + amount > self._total + _EPSILON:
                return None
            reservation_id = str(uuid.uuid4())
            self._reserved[reservation_id] = amount
            return reservation_id

    def release(self, reservation_id: str) -> None:
        with self._lock:
            self._reserved.pop(reservation_id, None)


@dataclass
class LossLimitTracker:
    """Daily/weekly realized-loss tracking with an explicit, configurable
    reset boundary in a named timezone -- never the server's local tz
    (RISK_ENGINE.md/task 'Daily Loss Reset')."""

    timezone_name: str = "UTC"
    realized_pnl_today: float = 0.0
    realized_pnl_week: float = 0.0
    day_boundary: datetime | None = None
    week_boundary: datetime | None = None

    def _tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone_name)

    def _day_start(self, at: datetime) -> datetime:
        local = at.astimezone(self._tz())
        start_local = local.replace(hour=0, minute=0, second=0, microsecond=0)
        return start_local.astimezone(UTC)

    def _week_start(self, at: datetime) -> datetime:
        local = at.astimezone(self._tz())
        start_of_day = local.replace(hour=0, minute=0, second=0, microsecond=0)
        start_of_week = start_of_day - timedelta(days=local.weekday())
        return start_of_week.astimezone(UTC)

    def roll_if_needed(self, at: datetime) -> None:
        day_start = self._day_start(at)
        if self.day_boundary is None or day_start > self.day_boundary:
            self.day_boundary = day_start
            self.realized_pnl_today = 0.0
        week_start = self._week_start(at)
        if self.week_boundary is None or week_start > self.week_boundary:
            self.week_boundary = week_start
            self.realized_pnl_week = 0.0

    def record_realized_pnl(self, pnl: float, at: datetime) -> None:
        self.roll_if_needed(at)
        self.realized_pnl_today += pnl
        self.realized_pnl_week += pnl


@dataclass
class DrawdownTracker:
    """Account-level peak-equity drawdown tracking (RISK_ENGINE.md 'Maximum
    Drawdown'). A trip requires manual reset by default (task 'Drawdown
    Recovery') -- `halted` does not clear itself when equity recovers."""

    peak_equity: float = 0.0
    current_equity: float = 0.0
    halted: bool = False
    halted_at: datetime | None = None
    halted_reason: str = ""

    def update_equity(self, equity: float) -> None:
        self.current_equity = equity
        self.peak_equity = max(self.peak_equity, equity)

    @property
    def drawdown_pct(self) -> float:
        if self.peak_equity <= 0:
            return 0.0
        return max(0.0, (self.peak_equity - self.current_equity) / self.peak_equity)

    def manual_reset(self) -> None:
        self.halted = False
        self.halted_at = None
        self.halted_reason = ""
        self.peak_equity = self.current_equity


@dataclass
class OrderFrequencyTracker:
    """Sliding-window order-frequency counters + duplicate-order fingerprint
    suppression (RISK_ENGINE.md/task 'Order Frequency' / 'Duplicate Order
    Protection')."""

    timestamps: list[datetime] = field(default_factory=list)
    recent_fingerprints: dict[str, datetime] = field(default_factory=dict)
    last_order_at: datetime | None = None

    def _prune(self, at: datetime) -> None:
        cutoff = at - timedelta(days=1)
        self.timestamps = [t for t in self.timestamps if t >= cutoff]
        self.recent_fingerprints = {
            k: v for k, v in self.recent_fingerprints.items() if v >= at - timedelta(hours=1)
        }

    def count_since(self, at: datetime, window: timedelta) -> int:
        self._prune(at)
        cutoff = at - window
        return sum(1 for t in self.timestamps if t >= cutoff)

    def is_duplicate(self, fingerprint: str, at: datetime, window_seconds: float) -> bool:
        self._prune(at)
        seen_at = self.recent_fingerprints.get(fingerprint)
        if seen_at is None:
            return False
        return (at - seen_at).total_seconds() <= window_seconds

    def record_order(self, fingerprint: str, at: datetime) -> None:
        self._prune(at)
        self.timestamps.append(at)
        self.recent_fingerprints[fingerprint] = at
        self.last_order_at = at


@dataclass
class CooldownTracker:
    """Per-market cooldown after entry/exit/loss/stop-loss events."""

    last_entry_at: dict[str, datetime] = field(default_factory=dict)
    last_exit_at: dict[str, datetime] = field(default_factory=dict)
    last_loss_at: dict[str, datetime] = field(default_factory=dict)
    last_stop_loss_at: dict[str, datetime] = field(default_factory=dict)

    def record_entry(self, market: str, at: datetime) -> None:
        self.last_entry_at[market] = at

    def record_exit(
        self, market: str, at: datetime, *, was_loss: bool, was_stop_loss: bool
    ) -> None:
        self.last_exit_at[market] = at
        if was_loss:
            self.last_loss_at[market] = at
        if was_stop_loss:
            self.last_stop_loss_at[market] = at

    def seconds_since(self, table: dict[str, datetime], market: str, at: datetime) -> float | None:
        last = table.get(market)
        if last is None:
            return None
        return (at - last).total_seconds()


@dataclass
class LossStreakTracker:
    """Consecutive-loss / performance-degradation gate per strategy
    (RISK_ENGINE.md/task 'Loss Streak Protection', 'Performance
    Degradation'). Never auto-tunes strategy parameters -- only reduces or
    pauses exposure."""

    consecutive_losses: dict[str, int] = field(default_factory=dict)
    paused_strategies: set[str] = field(default_factory=set)

    def record_trade_result(self, strategy_id: str, *, was_win: bool) -> int:
        if was_win:
            self.consecutive_losses[strategy_id] = 0
        else:
            self.consecutive_losses[strategy_id] = self.consecutive_losses.get(strategy_id, 0) + 1
        return self.consecutive_losses[strategy_id]

    def streak(self, strategy_id: str) -> int:
        return self.consecutive_losses.get(strategy_id, 0)

    def pause(self, strategy_id: str) -> None:
        self.paused_strategies.add(strategy_id)

    def resume(self, strategy_id: str) -> None:
        self.paused_strategies.discard(strategy_id)

    def is_paused(self, strategy_id: str) -> bool:
        return strategy_id in self.paused_strategies


class CircuitBreakerRegistry:
    """Tracks trip state for every `CircuitBreakerType`, independently
    resettable, with an append-only event trail."""

    def __init__(self) -> None:
        self._states: dict[CircuitBreakerType, CircuitBreakerState] = {
            bt: CircuitBreakerState(breaker_type=bt, tripped=False) for bt in CircuitBreakerType
        }
        self._events: list[CircuitBreakerEvent] = []

    def state(self, breaker_type: CircuitBreakerType) -> CircuitBreakerState:
        return self._states[breaker_type]

    def all_states(self) -> tuple[CircuitBreakerState, ...]:
        return tuple(self._states[bt] for bt in CircuitBreakerType)

    def any_tripped(self) -> bool:
        return any(s.tripped for s in self._states.values())

    def trip(
        self,
        breaker_type: CircuitBreakerType,
        *,
        reason: str,
        at: datetime,
        current_value: float | None = None,
        threshold: float | None = None,
    ) -> None:
        prior = self._states[breaker_type]
        self._states[breaker_type] = CircuitBreakerState(
            breaker_type=breaker_type,
            tripped=True,
            tripped_at=at,
            reason=reason,
            current_value=current_value,
            threshold=threshold,
            triggered_count=prior.triggered_count + 1,
            last_triggered_at=at,
        )
        self._events.append(
            CircuitBreakerEvent(
                breaker_type=breaker_type, timestamp=at, action="TRIPPED", reason=reason
            )
        )

    def reset(
        self, breaker_type: CircuitBreakerType, *, at: datetime, reason: str = "manual reset"
    ) -> None:
        prior = self._states[breaker_type]
        self._states[breaker_type] = CircuitBreakerState(
            breaker_type=breaker_type,
            tripped=False,
            triggered_count=prior.triggered_count,
            last_triggered_at=prior.last_triggered_at,
        )
        self._events.append(
            CircuitBreakerEvent(
                breaker_type=breaker_type, timestamp=at, action="RESET", reason=reason
            )
        )

    def events(self) -> tuple[CircuitBreakerEvent, ...]:
        return tuple(self._events)


class EmergencyStopController:
    """Global emergency stop. Blocks all *new* exposure-opening orders;
    exits/protective closes remain permitted per RISK_ENGINE.md/task
    'Emergency Stop'. Independent of, and in addition to, the kill switch."""

    def __init__(self) -> None:
        self._active = False
        self._events: list[EmergencyStopEvent] = []

    @property
    def active(self) -> bool:
        return self._active

    def activate(self, *, actor: str, reason: str, at: datetime) -> None:
        self._active = True
        self._events.append(
            EmergencyStopEvent(timestamp=at, activated=True, actor=actor, reason=reason)
        )

    def deactivate(self, *, actor: str, reason: str, at: datetime) -> None:
        self._active = False
        self._events.append(
            EmergencyStopEvent(timestamp=at, activated=False, actor=actor, reason=reason)
        )

    def events(self) -> tuple[EmergencyStopEvent, ...]:
        return tuple(self._events)


class KillSwitch:
    """Server-side kill switch. Must not rely on the frontend -- state lives
    here, checked first in the pipeline, defaulting OFF (RISK_ENGINE.md/task
    'Kill Switch'). An environment-level default can force it on for a whole
    deployment; the runtime toggle can only be *more* restrictive when an
    env override is active, never less."""

    def __init__(self, *, env_forced_on: bool = False) -> None:
        self._env_forced_on = env_forced_on
        self._enabled = env_forced_on

    @property
    def enabled(self) -> bool:
        return self._enabled or self._env_forced_on

    def enable(self) -> None:
        self._enabled = True

    def disable(self) -> None:
        if self._env_forced_on:
            raise PermissionError("kill switch is forced on by environment configuration")
        self._enabled = False


@dataclass
class PositionTracker:
    """Open-position and exposure bookkeeping keyed by market/strategy."""

    open_positions_by_asset: dict[str, int] = field(default_factory=dict)
    exposure_by_asset: dict[str, float] = field(default_factory=dict)
    exposure_by_strategy: dict[str, float] = field(default_factory=dict)

    @property
    def total_open_positions(self) -> int:
        return sum(self.open_positions_by_asset.values())

    @property
    def gross_exposure(self) -> float:
        return sum(self.exposure_by_asset.values())

    def add_exposure(self, *, market: str, strategy_id: str, amount: float) -> None:
        if amount == 0:
            return
        self.exposure_by_asset[market] = self.exposure_by_asset.get(market, 0.0) + amount
        self.exposure_by_strategy[strategy_id] = (
            self.exposure_by_strategy.get(strategy_id, 0.0) + amount
        )
        if amount > 0:
            self.open_positions_by_asset[market] = self.open_positions_by_asset.get(market, 0) + 1

    def remove_position(self, *, market: str, strategy_id: str, amount: float) -> None:
        self.exposure_by_asset[market] = max(0.0, self.exposure_by_asset.get(market, 0.0) - amount)
        self.exposure_by_strategy[strategy_id] = max(
            0.0, self.exposure_by_strategy.get(strategy_id, 0.0) - amount
        )
        if market in self.open_positions_by_asset:
            self.open_positions_by_asset[market] = max(0, self.open_positions_by_asset[market] - 1)


class RiskEngineState:
    """Aggregates all mutable Risk Engine bookkeeping behind one lock so a
    full evaluate-and-reserve cycle is atomic end to end."""

    def __init__(self, *, total_capital: float, daily_loss_reset_timezone: str = "UTC") -> None:
        self.lock = threading.RLock()
        self.capital = CapitalLedger(total_capital)
        self.loss_limits = LossLimitTracker(timezone_name=daily_loss_reset_timezone)
        self.drawdown = DrawdownTracker(peak_equity=total_capital, current_equity=total_capital)
        self.order_frequency = OrderFrequencyTracker()
        self.cooldown = CooldownTracker()
        self.loss_streaks = LossStreakTracker()
        self.circuit_breakers = CircuitBreakerRegistry()
        self.emergency_stop = EmergencyStopController()
        self.kill_switch = KillSwitch()
        self.positions = PositionTracker()
