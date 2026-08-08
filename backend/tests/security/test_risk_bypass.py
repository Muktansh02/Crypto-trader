"""CRITICAL SECURITY TESTS for the Risk Engine boundary (RISK_ENGINE.md/task
'Critical Security Tests', 'LLM Safety', 'Strategy Safety', 'Forecast
Safety'). Mirrors `tests/security/test_no_live_execution.py`'s structural
approach for the Strategy Engine.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.domain.risk import RiskDecision, RiskStatus
from app.risk.config import RiskConfiguration
from app.risk.context import RiskDecisionContext
from app.risk.security_guard import (
    assert_no_forbidden_imports_in_risk_package,
    find_credential_shaped_fields,
)
from tests.fixtures.risk_helpers import EPOCH, make_position, make_signal

RISK_PACKAGE_DIR = Path(__file__).resolve().parents[2] / "app" / "risk"


def test_risk_package_has_no_forbidden_imports() -> None:
    violations = assert_no_forbidden_imports_in_risk_package(RISK_PACKAGE_DIR)
    assert violations == [], "\n".join(str(v) for v in violations)


def test_risk_decision_context_has_no_credential_shaped_fields() -> None:
    flagged = find_credential_shaped_fields(RiskDecisionContext)
    assert flagged == []


def test_risk_configuration_has_no_credential_shaped_fields() -> None:
    flagged = find_credential_shaped_fields(RiskConfiguration)
    assert flagged == []


def test_risk_decision_has_no_credential_shaped_fields() -> None:
    flagged = find_credential_shaped_fields(RiskDecision)
    assert flagged == []


def test_risk_decision_cannot_be_constructed_with_approved_exceeding_requested() -> None:
    """ABSOLUTE RULE: an LLM, strategy, or forecast model cannot smuggle an
    inflated `RiskDecision` through any code path -- construction itself
    refuses it, independent of which caller tried."""
    with pytest.raises(ValueError):
        RiskDecision(
            timestamp=EPOCH,
            market="BTC/USDT",
            strategy_id="s1",
            signal_action="BUY",
            requested_quantity=1.0,
            approved_quantity=2.0,  # more than requested -- must be rejected
            requested_capital=100.0,
            approved_capital=100.0,
            risk_score=0.0,
            status=RiskStatus.APPROVED,
            reason="attempted bypass",
            max_allowed_exposure=1000.0,
            configuration_version=1,
        )


def test_risk_decision_cannot_be_constructed_with_capital_exceeding_requested() -> None:
    with pytest.raises(ValueError):
        RiskDecision(
            timestamp=EPOCH,
            market="BTC/USDT",
            strategy_id="s1",
            signal_action="BUY",
            requested_quantity=1.0,
            approved_quantity=1.0,
            requested_capital=100.0,
            approved_capital=200.0,  # more than requested
            risk_score=0.0,
            status=RiskStatus.APPROVED,
            reason="attempted bypass",
            max_allowed_exposure=1000.0,
            configuration_version=1,
        )


def test_rejected_decision_cannot_carry_nonzero_approved_amounts() -> None:
    with pytest.raises(ValueError):
        RiskDecision(
            timestamp=EPOCH,
            market="BTC/USDT",
            strategy_id="s1",
            signal_action="BUY",
            requested_quantity=1.0,
            approved_quantity=0.5,
            requested_capital=100.0,
            approved_capital=50.0,
            risk_score=1.0,
            status=RiskStatus.REJECTED,  # rejected but claims nonzero approval
            reason="attempted bypass",
            max_allowed_exposure=1000.0,
            configuration_version=1,
        )


def test_risk_configuration_hard_ceilings_cannot_be_bypassed_by_any_caller() -> None:
    """No caller -- LLM-suggested, strategy-suggested, or admin-typo'd -- can
    construct a `RiskConfiguration` above the hard platform ceilings; the
    check runs unconditionally in `__post_init__`, not behind a flag."""
    import datetime as dt

    from app.risk.config import HARD_MAX_RISK_PER_TRADE_PCT

    now = dt.datetime.now(dt.UTC)
    with pytest.raises(ValueError):
        RiskConfiguration(
            version=1,
            created_at=now,
            updated_at=now,
            actor="attempted-bypass",
            change_reason="attempted bypass",
            max_total_trading_capital=100_000.0,
            risk_per_trade_pct=HARD_MAX_RISK_PER_TRADE_PCT + 0.5,
        )


def test_strategy_context_object_graph_carries_no_execution_capability() -> None:
    """A `Signal`/`PositionState` handed into the Risk Engine (as produced by
    the Strategy Engine) exposes no method that could place an order --
    reuses the same reflection style as the Strategy Engine's own boundary
    test (tests/security/test_no_live_execution.py)."""
    signal = make_signal()
    position = make_position()
    forbidden_substrings = ("place_order", "submit", "execute", "send")
    for obj in (signal, position):
        for attr_name in dir(obj):
            if attr_name.startswith("_"):
                continue
            lowered = attr_name.lower()
            assert not any(
                f in lowered for f in forbidden_substrings
            ), f"{type(obj).__name__}.{attr_name} looks execution-capable"
