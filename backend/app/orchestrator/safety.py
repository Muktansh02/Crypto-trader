"""The final, independent DEMO-ONLY guard. Every orchestrator entry point
that could lead to order placement calls `assert_demo_only()` first —
belt-and-suspenders on top of `Settings.live_trading_enabled`'s hard clamp
(`app/core/config.py`) and the Risk Engine's own `LIVE_TRADING_ENABLED`
constant check (`app/risk/pipeline.py`). Three independent layers, per the
task's "multiple independent layers" requirement — not just a frontend
toggle, not just one central flag.
"""

from __future__ import annotations

from app.core.config import Settings


class LiveTradingAttemptedError(RuntimeError):
    """Raised, never caught internally, if anything ever tries to run the
    orchestrator against a non-demo execution mode. A test attempts to
    trigger this directly — see `tests/security/test_orchestrator_demo_only.py`."""


def assert_demo_only(settings: Settings) -> None:
    if settings.live_trading_enabled:  # pragma: no cover - structurally unreachable today
        raise LiveTradingAttemptedError(
            "Settings.live_trading_enabled is True — the orchestrator refuses to run. "
            "This should be structurally impossible; see app/core/config.py."
        )
