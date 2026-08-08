"""CRITICAL SECURITY TESTS for the AI Advisory / LLM layer.

Proves, per the task's "CRITICAL SECURITY TESTS" requirement:
  - The LLM layer cannot access exchange credentials.
  - The LLM layer cannot place orders.
  - The LLM layer cannot modify balances.
  - The LLM layer cannot bypass the strategy layer.
  - The LLM layer cannot bypass the (future) risk layer.
  - The LLM layer cannot enable live trading.
  - The LLM layer's own types carry no credential-shaped fields anywhere on
    the evidence/decision object graph.

Mirrors `tests/security/test_no_live_execution.py`'s approach for the
Strategy Engine.
"""

from __future__ import annotations

import inspect
from pathlib import Path

import pytest

from app.ai_advisory import evidence
from app.ai_advisory.config import LLMAdvisoryConfig
from app.ai_advisory.decision import LLMDecisionContext, LLMRawDecision
from app.ai_advisory.engine import LLMIntelligenceEngine
from app.ai_advisory.evidence import DecisionEvidence, PortfolioEvidence, RiskContextEvidence
from app.ai_advisory.security_guard import (
    assert_no_forbidden_imports,
    find_credential_shaped_fields,
)

_AI_ADVISORY_DIR = Path(__file__).resolve().parents[2] / "app" / "ai_advisory"


def test_no_forbidden_imports_in_ai_advisory_package() -> None:
    violations = assert_no_forbidden_imports(_AI_ADVISORY_DIR)
    assert violations == [], "\n".join(str(v) for v in violations)


@pytest.mark.parametrize(
    "model_cls",
    [
        DecisionEvidence,
        PortfolioEvidence,
        RiskContextEvidence,
        LLMRawDecision,
        LLMDecisionContext,
        evidence.StrategySignalEvidence,
        evidence.ForecastEvidence,
        evidence.PositionEvidence,
        evidence.NewsItem,
    ],
)
def test_no_credential_shaped_fields_on_evidence_or_decision_models(model_cls: type) -> None:
    hits = find_credential_shaped_fields(model_cls)
    assert hits == [], f"{model_cls.__name__} has credential-shaped fields: {hits}"


def test_llm_advisory_config_has_no_field_named_like_exchange_credential() -> None:
    """The config legitimately holds an LLM provider API key (SecretStr,
    never logged/dumped) — but must carry nothing exchange-shaped."""
    exchange_shaped = [
        name
        for name in LLMAdvisoryConfig.model_fields
        if "exchange" in name.lower() or "coindcx" in name.lower() or "withdrawal" in name.lower()
    ]
    assert exchange_shaped == []


def test_openrouter_api_key_is_a_secret_str_never_a_plain_string() -> None:
    """SecretStr's repr/str never reveal the value — `str(config)` and
    `repr(config)` must not leak it even if someone logs the config object."""
    config = LLMAdvisoryConfig(openrouter_api_key="sk-super-secret-value")  # type: ignore[arg-type]
    assert "sk-super-secret-value" not in str(config)
    assert "sk-super-secret-value" not in repr(config)
    assert "sk-super-secret-value" not in str(config.model_dump())


def test_engine_public_surface_has_no_order_placement_method() -> None:
    """The engine's only meaningful public method is `analyze` (plus
    read-only accessors) — nothing resembling `place_order`/`execute`/
    `submit`/`send_order`/`withdraw`."""
    forbidden_substrings = (
        "place_order",
        "submit",
        "execute",
        "withdraw",
        "send_order",
        "cancel_order",
    )
    public_methods = [
        name
        for name, _ in inspect.getmembers(LLMIntelligenceEngine, predicate=inspect.isfunction)
        if not name.startswith("_")
    ]
    for method in public_methods:
        lowered = method.lower()
        for bad in forbidden_substrings:
            assert bad not in lowered, f"LLMIntelligenceEngine.{method} looks execution-shaped"


def test_llm_decision_context_type_has_no_execution_method() -> None:
    """`LLMDecisionContext` is data-only: frozen, and its only "verb" method
    is the safe `.action` accessor — nothing that could place an order."""
    assert LLMDecisionContext.model_config.get("frozen") is True
    public_callables = [
        name
        for name, member in inspect.getmembers(LLMDecisionContext)
        if not name.startswith("_") and callable(member) and not isinstance(member, property)
    ]
    # Pydantic's own BaseModel API (model_dump, model_copy, etc.) is allowed;
    # nothing order/execution-shaped may be added on top of it.
    forbidden_substrings = ("place_order", "submit", "execute", "withdraw", "send_order")
    for name in public_callables:
        lowered = name.lower()
        for bad in forbidden_substrings:
            assert bad not in lowered


def test_decision_action_never_defaults_to_buy_or_sell_on_failure() -> None:
    """Structural guard for the "fail safe, not fail open" principle: any
    non-VALID `LLMDecisionContext.action` must be HOLD, never BUY/SELL."""
    from app.ai_advisory.decision import DecisionStatus

    for status in DecisionStatus:
        if status is DecisionStatus.VALID:
            continue
        ctx = LLMDecisionContext(
            market="BTCINR",
            timestamp=__import__("datetime").datetime(
                2024, 1, 1, tzinfo=__import__("datetime").UTC
            ),
            evidence_id="e1",
            evidence_version="evidence-v1",
            prompt_version="decision-analysis-v1",
            model="m",
            model_version="m",
            config_version="c1",
            status=status,
            decision=None,
            failure_reason="test",
        )
        assert ctx.action.value == "HOLD"


def test_mock_provider_cannot_reach_network() -> None:
    """The default/test provider path performs no I/O at all — proven by
    the absence of any socket/httpx usage in its module."""
    import app.ai_advisory.providers.mock as mock_module

    source = inspect.getsource(mock_module)
    assert "httpx" not in source
    assert "socket" not in source
    assert "requests" not in source
