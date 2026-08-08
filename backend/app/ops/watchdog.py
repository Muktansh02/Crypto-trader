"""Generic supervised-restart watchdog (task spec §"PROCESS SUPERVISION"/
§"WATCHDOG").

Wraps any long-running coroutine ("the task") in a restart-with-backoff
loop. If the task crashes more than `max_restarts` times within
`restart_window_seconds`, the watchdog stops restarting it and calls
`on_escalate` (mark unhealthy / halt new trades / alert) instead of retrying
forever — task spec: "prevent infinite rapid restart loops ... restart
limit, backoff, failure escalation."

Deliberately task-agnostic: it does not know or care whether the supervised
coroutine is a heartbeat loop, a market-data ingestion loop, or (once
Decision Pipeline exists) a trading bot loop — see DECISIONS.md ADR-032.
"""

from __future__ import annotations

import asyncio
import time
from collections import deque
from collections.abc import Awaitable, Callable

from app.core.logging import get_logger

logger = get_logger(__name__)

ClockFn = Callable[[], float]
SleepFn = Callable[[float], Awaitable[None]]
EscalateFn = Callable[[BaseException], Awaitable[None]]


class Watchdog:
    def __init__(
        self,
        *,
        name: str,
        coro_factory: Callable[[], Awaitable[None]],
        max_restarts: int = 5,
        restart_window_seconds: float = 300.0,
        backoff_base_seconds: float = 1.0,
        backoff_max_seconds: float = 60.0,
        on_escalate: EscalateFn | None = None,
        clock: ClockFn | None = None,
        sleep_fn: SleepFn | None = None,
    ) -> None:
        self._name = name
        self._coro_factory = coro_factory
        self._max_restarts = max_restarts
        self._restart_window_seconds = restart_window_seconds
        self._backoff_base_seconds = backoff_base_seconds
        self._backoff_max_seconds = backoff_max_seconds
        self._on_escalate = on_escalate
        self._clock = clock or time.monotonic
        self._sleep_fn = sleep_fn or asyncio.sleep
        self.restart_count = 0
        self.escalated = False

    async def run_forever(self) -> None:
        """Runs until the supervised coroutine returns normally (a clean,
        intentional stop) or the watchdog escalates after exhausting its
        restart budget. Never swallows `asyncio.CancelledError` — an
        external shutdown request must still propagate."""
        restart_times: deque[float] = deque()
        attempt = 0
        while True:
            try:
                await self._coro_factory()
                logger.info("watchdog_task_completed", name=self._name)
                return
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - supervising arbitrary tasks
                now = self._clock()
                restart_times.append(now)
                while restart_times and now - restart_times[0] > self._restart_window_seconds:
                    restart_times.popleft()
                attempt += 1
                self.restart_count += 1
                logger.error(
                    "watchdog_task_crashed",
                    name=self._name,
                    error=str(exc),
                    restarts_in_window=len(restart_times),
                    max_restarts=self._max_restarts,
                )
                if len(restart_times) > self._max_restarts:
                    self.escalated = True
                    logger.critical(
                        "watchdog_escalation",
                        name=self._name,
                        restarts_in_window=len(restart_times),
                        window_seconds=self._restart_window_seconds,
                    )
                    if self._on_escalate is not None:
                        await self._on_escalate(exc)
                    return
                delay = min(
                    self._backoff_max_seconds,
                    self._backoff_base_seconds * (2 ** (attempt - 1)),
                )
                await self._sleep_fn(delay)
