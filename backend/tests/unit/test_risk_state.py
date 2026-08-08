from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.domain.risk import CircuitBreakerType
from app.risk.state import (
    CapitalLedger,
    CooldownTracker,
    DrawdownTracker,
    EmergencyStopController,
    KillSwitch,
    LossLimitTracker,
    LossStreakTracker,
    OrderFrequencyTracker,
    PositionTracker,
)

EPOCH = datetime(2024, 1, 1, 12, 0, 0, tzinfo=UTC)


def test_capital_ledger_reserve_and_release() -> None:
    ledger = CapitalLedger(1000.0)
    assert ledger.available() == 1000.0
    rid = ledger.try_reserve(400.0)
    assert rid is not None
    assert ledger.available() == 600.0
    ledger.release(rid)
    assert ledger.available() == 1000.0


def test_capital_ledger_rejects_over_reservation() -> None:
    ledger = CapitalLedger(1000.0)
    assert ledger.try_reserve(1000.0) is not None
    assert ledger.try_reserve(1.0) is None  # nothing left


def test_capital_ledger_rejects_negative() -> None:
    ledger = CapitalLedger(1000.0)
    with pytest.raises(ValueError):
        ledger.try_reserve(-1.0)


def test_loss_limit_tracker_resets_on_new_day_in_configured_timezone() -> None:
    tracker = LossLimitTracker(timezone_name="Asia/Kolkata")
    day1 = datetime(2024, 1, 1, 10, 0, tzinfo=UTC)  # ~15:30 IST
    tracker.record_realized_pnl(-500.0, day1)
    assert tracker.realized_pnl_today == -500.0

    # Still within the same IST day (just before midnight IST == 18:29 UTC).
    same_day = datetime(2024, 1, 1, 18, 0, tzinfo=UTC)
    tracker.record_realized_pnl(-100.0, same_day)
    assert tracker.realized_pnl_today == -600.0

    # Past midnight IST (>= 18:30 UTC) -> new day, resets.
    next_day = datetime(2024, 1, 1, 19, 0, tzinfo=UTC)
    tracker.roll_if_needed(next_day)
    assert tracker.realized_pnl_today == 0.0


def test_loss_limit_tracker_weekly_boundary() -> None:
    tracker = LossLimitTracker(timezone_name="UTC")
    monday = datetime(2024, 1, 1, 10, 0, tzinfo=UTC)  # Monday
    tracker.record_realized_pnl(-1000.0, monday)
    friday = datetime(2024, 1, 5, 10, 0, tzinfo=UTC)
    tracker.record_realized_pnl(-500.0, friday)
    assert tracker.realized_pnl_week == -1500.0
    next_monday = datetime(2024, 1, 8, 10, 0, tzinfo=UTC)
    tracker.roll_if_needed(next_monday)
    assert tracker.realized_pnl_week == 0.0


def test_drawdown_tracker_computes_pct_and_requires_manual_reset() -> None:
    tracker = DrawdownTracker(peak_equity=100_000.0, current_equity=100_000.0)
    tracker.update_equity(90_000.0)
    assert tracker.drawdown_pct == pytest.approx(0.10)
    tracker.halted = True
    tracker.halted_reason = "test"
    # Recovering equity does NOT auto-clear the halt.
    tracker.update_equity(100_000.0)
    assert tracker.halted is True
    tracker.manual_reset()
    assert tracker.halted is False
    assert tracker.peak_equity == 100_000.0


def test_order_frequency_tracker_counts_and_dedups() -> None:
    tracker = OrderFrequencyTracker()
    tracker.record_order("fp1", EPOCH)
    assert tracker.count_since(EPOCH, timedelta(minutes=1)) == 1
    assert tracker.is_duplicate("fp1", EPOCH + timedelta(seconds=10), window_seconds=60) is True
    assert tracker.is_duplicate("fp1", EPOCH + timedelta(seconds=120), window_seconds=60) is False
    assert tracker.is_duplicate("fp2", EPOCH, window_seconds=60) is False


def test_cooldown_tracker_seconds_since() -> None:
    tracker = CooldownTracker()
    tracker.record_entry("BTC/USDT", EPOCH)
    later = EPOCH + timedelta(seconds=30)
    assert tracker.seconds_since(tracker.last_entry_at, "BTC/USDT", later) == 30.0
    assert tracker.seconds_since(tracker.last_entry_at, "ETH/USDT", later) is None


def test_loss_streak_tracker_pause_resume() -> None:
    tracker = LossStreakTracker()
    for _ in range(3):
        streak = tracker.record_trade_result("s1", was_win=False)
    assert streak == 3
    tracker.pause("s1")
    assert tracker.is_paused("s1") is True
    tracker.resume("s1")
    assert tracker.is_paused("s1") is False
    tracker.record_trade_result("s1", was_win=True)
    assert tracker.streak("s1") == 0


def test_circuit_breaker_registry_trip_and_reset() -> None:
    from app.risk.state import CircuitBreakerRegistry

    registry = CircuitBreakerRegistry()
    assert registry.any_tripped() is False
    registry.trip(CircuitBreakerType.DAILY_LOSS, reason="limit reached", at=EPOCH)
    assert registry.any_tripped() is True
    assert registry.state(CircuitBreakerType.DAILY_LOSS).tripped is True
    registry.reset(CircuitBreakerType.DAILY_LOSS, at=EPOCH)
    assert registry.any_tripped() is False
    events = registry.events()
    assert len(events) == 2
    assert events[0].action == "TRIPPED"
    assert events[1].action == "RESET"


def test_emergency_stop_controller() -> None:
    controller = EmergencyStopController()
    assert controller.active is False
    controller.activate(actor="admin", reason="test", at=EPOCH)
    assert controller.active is True
    controller.deactivate(actor="admin", reason="resolved", at=EPOCH)
    assert controller.active is False
    assert len(controller.events()) == 2


def test_kill_switch_default_off_and_toggleable() -> None:
    switch = KillSwitch()
    assert switch.enabled is False
    switch.enable()
    assert switch.enabled is True
    switch.disable()
    assert switch.enabled is False


def test_kill_switch_env_forced_on_cannot_be_disabled() -> None:
    switch = KillSwitch(env_forced_on=True)
    assert switch.enabled is True
    with pytest.raises(PermissionError):
        switch.disable()


def test_position_tracker_add_and_remove_exposure() -> None:
    tracker = PositionTracker()
    tracker.add_exposure(market="BTC/USDT", strategy_id="s1", amount=1000.0)
    assert tracker.gross_exposure == 1000.0
    assert tracker.total_open_positions == 1
    tracker.remove_position(market="BTC/USDT", strategy_id="s1", amount=1000.0)
    assert tracker.gross_exposure == 0.0
    assert tracker.total_open_positions == 0
