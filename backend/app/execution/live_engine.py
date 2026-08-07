"""`LiveExecutionEngine` — permanently disabled stub (task spec: "LIVE
TRADING must remain disabled/stubbed").

This class deliberately:
- Has no constructor parameter, attribute, or import referencing any
  `ExchangeProvider`, HTTP client, or CoinDCX module at all — there is
  nothing here that *could* place a real order, not just a flag that
  prevents it.
- Raises unconditionally from every method, regardless of arguments,
  regardless of `Settings.live_trading_enabled` (which is independently
  hard-clamped `False` in `app/core/config.py` — this is defense in depth,
  not the only safeguard, matching the pattern already established for
  `app/exchanges/base.py::ExecutionInterface`).

`tests/security/test_no_live_execution.py` asserts both: that no method on
this class returns successfully under any input, and (via `ast`-based static
scanning of this module's imports) that no live exchange client is even
importable from here.
"""

from __future__ import annotations

from app.domain.trading import Order
from app.execution.interface import ExecutionEngine

LIVE_EXECUTION_DISABLED_REASON = (
    "Live trading is not implemented in this phase. See ROADMAP.md Phase 12 "
    "(Live Trading Enablement) — it is gated behind the Risk Engine (Phase 5), "
    "Decision Pipeline (Phase 10), and Forward Testing (Phase 11), none of "
    "which exist yet. Settings.live_trading_enabled is also hard-clamped "
    "False independently of this class (app/core/config.py)."
)


class LiveTradingDisabledError(RuntimeError):
    def __init__(self, message: str = LIVE_EXECUTION_DISABLED_REASON):
        super().__init__(message)


class LiveExecutionEngine(ExecutionEngine):
    """Unimplemented on purpose. Do not add exchange-adapter wiring here
    without first completing repo ROADMAP.md Phases 5/10/11/12 and updating
    `SECURITY.md`/`RISK_ENGINE.md` accordingly."""

    @property
    def mode(self) -> str:
        return "live"

    def __init__(self, *_args, **_kwargs) -> None:
        raise LiveTradingDisabledError()

    async def cancel_order(self, order: Order, *, reason: str = "", **_context) -> Order:
        raise LiveTradingDisabledError()

    async def submit_order(self, *_args, **_kwargs) -> Order:
        raise LiveTradingDisabledError()
