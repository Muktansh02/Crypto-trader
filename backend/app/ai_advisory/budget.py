"""Budget guard.

Task requirement "BUDGET GUARD": configurable daily/monthly LLM budget,
maximum cost per request, maximum requests per hour. When the budget is
reached, the LLM layer becomes unavailable and the system falls back to
deterministic strategies without crashing (`engine.py` implements the
fallback; this module only enforces the ceiling).

In-memory, per-process — matches every other piece of state in this
repository (no DB yet). A restart resets spend counters; this is a known
limitation documented in `docs/llm-architecture.md`, acceptable given the
platform is DEMO-only (`LIVE_TRADING_ENABLED=false`) and the budget figures
are intentionally small.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass

from app.ai_advisory.errors import BudgetExceededError


@dataclass
class _SpendRecord:
    timestamp: float
    cost_usd: float


class BudgetGuard:
    def __init__(
        self,
        *,
        daily_budget_usd: float,
        monthly_budget_usd: float,
        max_cost_per_request_usd: float,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._daily_budget_usd = daily_budget_usd
        self._monthly_budget_usd = monthly_budget_usd
        self._max_cost_per_request_usd = max_cost_per_request_usd
        self._clock = clock or time.time
        self._records: list[_SpendRecord] = []

    def _evict_expired(self) -> None:
        cutoff = self._clock() - 31 * 24 * 3600
        self._records = [r for r in self._records if r.timestamp >= cutoff]

    def _spend_within(self, seconds: float) -> float:
        cutoff = self._clock() - seconds
        return sum(r.cost_usd for r in self._records if r.timestamp >= cutoff)

    @property
    def daily_spend_usd(self) -> float:
        return self._spend_within(24 * 3600)

    @property
    def monthly_spend_usd(self) -> float:
        return self._spend_within(31 * 24 * 3600)

    def check_pre_call(self, estimated_cost_usd: float) -> None:
        """Called BEFORE issuing a provider request. Raises
        `BudgetExceededError` without recording anything — a rejected call
        must never itself count against the budget."""
        if estimated_cost_usd > self._max_cost_per_request_usd:
            raise BudgetExceededError(
                f"estimated cost ${estimated_cost_usd:.4f} exceeds "
                f"max_cost_per_request_usd ${self._max_cost_per_request_usd:.4f}"
            )
        self._evict_expired()
        if self.daily_spend_usd + estimated_cost_usd > self._daily_budget_usd:
            raise BudgetExceededError(
                f"daily budget exhausted: ${self.daily_spend_usd:.4f} spent, "
                f"${self._daily_budget_usd:.4f} limit"
            )
        if self.monthly_spend_usd + estimated_cost_usd > self._monthly_budget_usd:
            raise BudgetExceededError(
                f"monthly budget exhausted: ${self.monthly_spend_usd:.4f} spent, "
                f"${self._monthly_budget_usd:.4f} limit"
            )

    def record_spend(self, actual_cost_usd: float) -> None:
        self._records.append(_SpendRecord(timestamp=self._clock(), cost_usd=actual_cost_usd))
