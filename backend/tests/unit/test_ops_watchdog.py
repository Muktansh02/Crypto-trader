from __future__ import annotations

import asyncio

import pytest

from app.ops.watchdog import Watchdog


async def _noop_sleep(_seconds: float) -> None:
    return None


async def test_task_completing_normally_stops_the_watchdog_without_restart() -> None:
    calls = 0

    async def factory() -> None:
        nonlocal calls
        calls += 1

    wd = Watchdog(name="t", coro_factory=factory, sleep_fn=_noop_sleep)
    await wd.run_forever()
    assert calls == 1
    assert wd.restart_count == 0
    assert wd.escalated is False


async def test_crashing_task_restarts_until_it_succeeds() -> None:
    attempts = 0

    async def factory() -> None:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise RuntimeError(f"boom {attempts}")

    wd = Watchdog(
        name="t",
        coro_factory=factory,
        max_restarts=5,
        restart_window_seconds=300,
        sleep_fn=_noop_sleep,
    )
    await wd.run_forever()
    assert attempts == 3
    assert wd.restart_count == 2
    assert wd.escalated is False


async def test_escalation_after_exceeding_restart_budget() -> None:
    escalated_with: list[BaseException] = []

    async def factory() -> None:
        raise RuntimeError("always fails")

    async def on_escalate(exc: BaseException) -> None:
        escalated_with.append(exc)

    wd = Watchdog(
        name="t",
        coro_factory=factory,
        max_restarts=2,
        restart_window_seconds=300,
        sleep_fn=_noop_sleep,
        on_escalate=on_escalate,
    )
    await wd.run_forever()
    assert wd.escalated is True
    # 3 restarts recorded before exceeding a budget of 2 within the window.
    assert wd.restart_count == 3
    assert len(escalated_with) == 1
    assert "always fails" in str(escalated_with[0])


async def test_old_restarts_outside_window_do_not_count_toward_escalation() -> None:
    attempts = 0
    fake_time = [0.0]

    def clock() -> float:
        return fake_time[0]

    async def factory() -> None:
        nonlocal attempts
        attempts += 1
        # First 3 attempts fail, far apart in fake time (outside the window
        # each time) — should never escalate despite failing repeatedly.
        fake_time[0] += 1000.0
        if attempts <= 3:
            raise RuntimeError("boom")

    wd = Watchdog(
        name="t",
        coro_factory=factory,
        max_restarts=1,
        restart_window_seconds=10.0,
        clock=clock,
        sleep_fn=_noop_sleep,
    )
    await wd.run_forever()
    assert wd.escalated is False
    assert attempts == 4


async def test_cancelled_error_propagates_without_restart() -> None:
    async def factory() -> None:
        raise asyncio.CancelledError()

    wd = Watchdog(name="t", coro_factory=factory, sleep_fn=_noop_sleep)
    with pytest.raises(asyncio.CancelledError):
        await wd.run_forever()
    assert wd.restart_count == 0
