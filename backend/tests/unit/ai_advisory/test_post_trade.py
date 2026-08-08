from __future__ import annotations

import json

from app.ai_advisory.audit import DecisionOutcome
from app.ai_advisory.budget import BudgetGuard
from app.ai_advisory.decision import DecisionStatus, LLMDecisionContext
from app.ai_advisory.post_trade import analyze_post_trade
from app.ai_advisory.providers.mock import MockLLMProvider, unavailable_provider
from app.ai_advisory.rate_limit import RateLimiterGroup
from tests.fixtures.sample_evidence import sample_evidence

_GOOD_POST_TRADE_PAYLOAD = {
    "consistent_with_evidence": "YES",
    "misleading_evidence": [],
    "missing_evidence": ["no forecast was available at the time"],
    "summary": "The original BUY was well-supported by trend and momentum evidence.",
}


def _original_decision(evidence) -> LLMDecisionContext:
    return LLMDecisionContext(
        market=evidence.market,
        timestamp=evidence.timestamp,
        evidence_id=evidence.evidence_id,
        evidence_version=evidence.evidence_version,
        prompt_version="decision-analysis-v1",
        model="m",
        model_version="m",
        config_version="c1",
        status=DecisionStatus.FALLBACK_NO_LLM,
        decision=None,
        failure_reason="n/a for this test",
    )


def _outcome(decision_id: str, evidence) -> DecisionOutcome:
    return DecisionOutcome(
        decision_id=decision_id,
        market=evidence.market,
        timestamp=evidence.timestamp,
        expected_direction="UP",
        actual_direction="UP",
        return_after_horizon_pct=1.5,
        pnl_if_executed=15.0,
        was_executed=True,
    )


async def test_post_trade_analysis_happy_path() -> None:
    evidence = sample_evidence()
    original = _original_decision(evidence)
    provider = MockLLMProvider(responses=[json.dumps(_GOOD_POST_TRADE_PAYLOAD)])
    result = await analyze_post_trade(
        provider=provider,
        model="m",
        budget=BudgetGuard(
            daily_budget_usd=1.0, monthly_budget_usd=10.0, max_cost_per_request_usd=0.5
        ),
        rate_limiter=RateLimiterGroup(max_per_minute=10, max_per_hour=100, max_concurrent=2),
        original_evidence=evidence,
        original_decision=original,
        outcome=_outcome(original.decision_id, evidence),
    )
    assert result.status == "VALID"
    assert result.consistent_with_evidence == "YES"
    assert result.original_decision_id == original.decision_id


async def test_post_trade_analysis_never_mutates_original_decision() -> None:
    evidence = sample_evidence()
    original = _original_decision(evidence)
    before = original.model_dump()
    provider = MockLLMProvider(responses=[json.dumps(_GOOD_POST_TRADE_PAYLOAD)])
    await analyze_post_trade(
        provider=provider,
        model="m",
        budget=BudgetGuard(
            daily_budget_usd=1.0, monthly_budget_usd=10.0, max_cost_per_request_usd=0.5
        ),
        rate_limiter=RateLimiterGroup(max_per_minute=10, max_per_hour=100, max_concurrent=2),
        original_evidence=evidence,
        original_decision=original,
        outcome=_outcome(original.decision_id, evidence),
    )
    assert original.model_dump() == before  # frozen model, structurally unchanged


async def test_post_trade_analysis_provider_failure_yields_failure_result() -> None:
    evidence = sample_evidence()
    original = _original_decision(evidence)
    result = await analyze_post_trade(
        provider=unavailable_provider(),
        model="m",
        budget=BudgetGuard(
            daily_budget_usd=1.0, monthly_budget_usd=10.0, max_cost_per_request_usd=0.5
        ),
        rate_limiter=RateLimiterGroup(max_per_minute=10, max_per_hour=100, max_concurrent=2),
        original_evidence=evidence,
        original_decision=original,
        outcome=_outcome(original.decision_id, evidence),
    )
    assert result.status == "PROVIDER_ERROR"
    assert result.consistent_with_evidence is None


async def test_post_trade_analysis_budget_exceeded() -> None:
    evidence = sample_evidence()
    original = _original_decision(evidence)
    provider = MockLLMProvider(responses=[json.dumps(_GOOD_POST_TRADE_PAYLOAD)])
    result = await analyze_post_trade(
        provider=provider,
        model="m",
        budget=BudgetGuard(
            daily_budget_usd=0.0000001, monthly_budget_usd=10.0, max_cost_per_request_usd=10.0
        ),
        rate_limiter=RateLimiterGroup(max_per_minute=10, max_per_hour=100, max_concurrent=2),
        original_evidence=evidence,
        original_decision=original,
        outcome=_outcome(original.decision_id, evidence),
    )
    assert result.status == "BUDGET_EXCEEDED"


async def test_post_trade_analysis_invalid_response_rejected() -> None:
    evidence = sample_evidence()
    original = _original_decision(evidence)
    provider = MockLLMProvider(responses=["not json"])
    result = await analyze_post_trade(
        provider=provider,
        model="m",
        budget=BudgetGuard(
            daily_budget_usd=1.0, monthly_budget_usd=10.0, max_cost_per_request_usd=0.5
        ),
        rate_limiter=RateLimiterGroup(max_per_minute=10, max_per_hour=100, max_concurrent=2),
        original_evidence=evidence,
        original_decision=original,
        outcome=_outcome(original.decision_id, evidence),
    )
    assert result.status == "REJECTED_INVALID_SCHEMA"
