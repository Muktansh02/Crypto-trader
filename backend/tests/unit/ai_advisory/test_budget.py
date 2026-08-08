from __future__ import annotations

import pytest

from app.ai_advisory.budget import BudgetGuard
from app.ai_advisory.errors import BudgetExceededError


def test_budget_allows_call_within_limits() -> None:
    guard = BudgetGuard(daily_budget_usd=1.0, monthly_budget_usd=10.0, max_cost_per_request_usd=0.5)
    guard.check_pre_call(0.1)  # should not raise


def test_budget_rejects_call_exceeding_per_request_cap() -> None:
    guard = BudgetGuard(
        daily_budget_usd=10.0, monthly_budget_usd=100.0, max_cost_per_request_usd=0.05
    )
    with pytest.raises(BudgetExceededError, match="max_cost_per_request_usd"):
        guard.check_pre_call(0.10)


def test_budget_rejects_once_daily_budget_exhausted() -> None:
    clock = [0.0]
    guard = BudgetGuard(
        daily_budget_usd=0.10,
        monthly_budget_usd=10.0,
        max_cost_per_request_usd=0.10,
        clock=lambda: clock[0],
    )
    guard.check_pre_call(0.06)
    guard.record_spend(0.06)
    with pytest.raises(BudgetExceededError, match="daily budget"):
        guard.check_pre_call(0.06)


def test_budget_rejects_once_monthly_budget_exhausted() -> None:
    clock = [0.0]
    guard = BudgetGuard(
        daily_budget_usd=100.0,
        monthly_budget_usd=0.10,
        max_cost_per_request_usd=0.10,
        clock=lambda: clock[0],
    )
    guard.check_pre_call(0.06)
    guard.record_spend(0.06)
    with pytest.raises(BudgetExceededError, match="monthly budget"):
        guard.check_pre_call(0.06)


def test_rejected_precheck_does_not_count_as_spend() -> None:
    """A call rejected before it ever reaches the provider must not itself
    consume budget — repeated rejections must not compound."""
    clock = [0.0]
    guard = BudgetGuard(
        daily_budget_usd=0.05,
        monthly_budget_usd=10.0,
        max_cost_per_request_usd=1.0,
        clock=lambda: clock[0],
    )
    for _ in range(5):
        with pytest.raises(BudgetExceededError):
            guard.check_pre_call(0.10)
    assert guard.daily_spend_usd == 0.0


def test_spend_outside_daily_window_does_not_count_toward_daily_budget() -> None:
    clock = [0.0]
    guard = BudgetGuard(
        daily_budget_usd=0.05,
        monthly_budget_usd=10.0,
        max_cost_per_request_usd=1.0,
        clock=lambda: clock[0],
    )
    guard.record_spend(0.04)
    clock[0] = 25 * 3600  # 25 hours later — outside the 24h daily window
    assert guard.daily_spend_usd == 0.0
    guard.check_pre_call(0.04)  # should not raise now
