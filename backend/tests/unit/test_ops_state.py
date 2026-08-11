from __future__ import annotations

from app.ops.state import OperationalState, SystemStateService


def test_starts_normal_by_default() -> None:
    svc = SystemStateService()
    assert svc.state == OperationalState.NORMAL
    assert svc.blocks_new_orders() is False


def test_starts_in_maintenance_when_configured() -> None:
    svc = SystemStateService(maintenance_mode=True)
    assert svc.state == OperationalState.MAINTENANCE
    assert svc.blocks_new_orders() is True


def test_set_state_transitions_and_blocks() -> None:
    svc = SystemStateService()
    transition = svc.set_state(OperationalState.HALTED, reason="db down", actor="watchdog")
    assert svc.state == OperationalState.HALTED
    assert svc.blocks_new_orders() is True
    assert transition.previous_state == OperationalState.NORMAL
    assert transition.reason == "db down"
    assert transition.actor == "watchdog"


def test_history_is_bounded_and_ordered() -> None:
    svc = SystemStateService(history_limit=3)
    svc.set_state(OperationalState.DEGRADED, reason="a")
    svc.set_state(OperationalState.NORMAL, reason="b")
    svc.set_state(OperationalState.HALTED, reason="c")
    history = svc.history(limit=10)
    assert len(history) == 3
    assert [t.reason for t in history] == ["a", "b", "c"]


def test_recovering_to_normal_unblocks() -> None:
    svc = SystemStateService()
    svc.set_state(OperationalState.HALTED, reason="incident")
    assert svc.blocks_new_orders() is True
    svc.set_state(OperationalState.NORMAL, reason="resolved")
    assert svc.blocks_new_orders() is False
