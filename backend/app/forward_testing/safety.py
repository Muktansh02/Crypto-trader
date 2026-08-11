"""DEMO-ONLY enforcement for Forward Testing — layered on top of, not
instead of, the three independent checks `docs/autonomous-demo.md` §5
already documents (`Settings.live_trading_enabled` hard clamp,
`app.risk.config.LIVE_TRADING_ENABLED` module constant, and
`app.orchestrator.safety.assert_demo_only`). This module adds a fourth,
forward-testing-specific layer: `ForwardTestSessionConfig.mode` is a fixed
`Literal["demo"]` (see `models.py`) so a live configuration is REJECTED at
construction time, before any of the other three layers are even reached —
task spec "CRITICAL SAFETY TEST: Attempt to configure forward test as
live -> Expected: REJECTED".
"""

from __future__ import annotations

from app.core.config import Settings
from app.orchestrator.safety import LiveTradingAttemptedError, assert_demo_only
from app.risk.config import DEMO_ONLY, LIVE_TRADING_ENABLED

__all__ = ["LiveTradingAttemptedError", "assert_forward_test_demo_only"]


def assert_forward_test_demo_only(settings: Settings) -> None:
    """Called as the literal first statement of `ForwardTestRunner.start()`
    — mirrors `TradingOrchestrator.start()`'s own first-statement pattern
    (verified structurally, not just documented, by
    `tests/security/test_forward_testing_demo_only.py`)."""
    assert_demo_only(settings)
    if LIVE_TRADING_ENABLED or not DEMO_ONLY:  # pragma: no cover - structurally impossible today
        raise LiveTradingAttemptedError(
            "app.risk.config.LIVE_TRADING_ENABLED/DEMO_ONLY do not permit forward testing to run."
        )
