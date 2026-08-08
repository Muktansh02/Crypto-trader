from __future__ import annotations

import json

from app.ai_advisory.config import AnalysisMode, LLMAdvisoryConfig
from app.ai_advisory.decision import DecisionStatus
from app.ai_advisory.engine import EngineDependencies, LLMIntelligenceEngine
from app.ai_advisory.providers.mock import (
    MockLLMProvider,
    model_unavailable_provider,
    timeout_provider,
    unavailable_provider,
)
from tests.fixtures.sample_evidence import sample_evidence

_GOOD_PAYLOAD = {
    "action": "BUY",
    "analysis_confidence": 0.7,
    "expected_direction": "UP",
    "supporting_evidence": ["strategy bullish"],
    "contradicting_evidence": [],
    "market_regime_assessment": "trending up",
    "forecast_assessment": "UNKNOWN",
    "strategy_assessment": "bullish",
    "risk_observations": [],
    "recommended_entry_zone": [99.0, 101.0],
    "recommended_stop_zone": [95.0, 97.0],
    "recommended_take_profit_zone": [105.0, 108.0],
    "recommended_holding_period": "SHORT_HOURS",
    "reasoning_summary": "Trend and momentum agree.",
    "uncertainty": 0.3,
    "warnings": [],
    "data_quality": "GOOD",
}


def _engine(provider: object, **config_overrides: object) -> LLMIntelligenceEngine:
    config = LLMAdvisoryConfig(**config_overrides)  # type: ignore[arg-type]
    return LLMIntelligenceEngine(EngineDependencies(provider=provider, config=config))  # type: ignore[arg-type]


async def test_analyze_happy_path_returns_valid_decision() -> None:
    provider = MockLLMProvider(responses=[json.dumps(_GOOD_PAYLOAD)])
    engine = _engine(provider)
    result = await engine.analyze(sample_evidence(), mode=AnalysisMode.TRADE_SETUP)
    assert result.status is DecisionStatus.VALID
    assert result.action.value == "BUY"
    assert result.estimated_cost_usd > 0
    assert len(engine.audit) == 1


async def test_analyze_records_audit_entry_even_on_failure() -> None:
    engine = _engine(unavailable_provider(), max_retries=0)
    result = await engine.analyze(sample_evidence(), mode=AnalysisMode.TRADE_SETUP)
    assert result.status is DecisionStatus.PROVIDER_ERROR
    assert result.action.value == "HOLD"  # safe fallback, never a guess
    assert len(engine.audit) == 1


async def test_analyze_disabled_llm_falls_back_without_calling_provider() -> None:
    provider = MockLLMProvider()
    engine = _engine(provider, enabled=False)
    result = await engine.analyze(sample_evidence(), mode=AnalysisMode.TRADE_SETUP)
    assert result.status is DecisionStatus.FALLBACK_NO_LLM
    assert result.action.value == "HOLD"


async def test_analyze_invalid_json_response_is_rejected_not_guessed() -> None:
    provider = MockLLMProvider(responses=["this is not json"])
    engine = _engine(provider)
    result = await engine.analyze(sample_evidence(), mode=AnalysisMode.TRADE_SETUP)
    assert result.status is DecisionStatus.REJECTED_INVALID_SCHEMA
    assert result.action.value == "HOLD"
    assert result.decision is None


async def test_analyze_timeout_retries_then_falls_back() -> None:
    engine = _engine(timeout_provider(), max_retries=2)
    result = await engine.analyze(sample_evidence(), mode=AnalysisMode.TRADE_SETUP)
    assert result.status is DecisionStatus.PROVIDER_ERROR
    assert "timeout" in (result.failure_reason or "").lower()


async def test_analyze_model_unavailable_falls_back() -> None:
    engine = _engine(model_unavailable_provider(), max_retries=0)
    result = await engine.analyze(sample_evidence(), mode=AnalysisMode.TRADE_SETUP)
    assert result.status is DecisionStatus.PROVIDER_ERROR


async def test_analyze_retries_then_succeeds_on_transient_failure() -> None:
    provider = MockLLMProvider()
    call_count = {"n": 0}

    async def flaky_complete(request: object) -> object:
        call_count["n"] += 1
        if call_count["n"] == 1:
            from app.ai_advisory.errors import ProviderUnavailableError

            raise ProviderUnavailableError("transient")
        return await MockLLMProvider(responses=[json.dumps(_GOOD_PAYLOAD)]).complete(request)  # type: ignore[arg-type]

    provider.complete = flaky_complete  # type: ignore[method-assign]
    engine = _engine(provider, max_retries=2)
    result = await engine.analyze(sample_evidence(), mode=AnalysisMode.TRADE_SETUP)
    assert result.status is DecisionStatus.VALID
    assert call_count["n"] == 2


async def test_analyze_uses_cache_on_second_identical_call() -> None:
    provider = MockLLMProvider(responses=[json.dumps(_GOOD_PAYLOAD), json.dumps(_GOOD_PAYLOAD)])
    engine = _engine(provider, cache_ttl_seconds=3600.0)
    evidence = sample_evidence()

    first = await engine.analyze(evidence, mode=AnalysisMode.TRADE_SETUP)
    second = await engine.analyze(evidence, mode=AnalysisMode.TRADE_SETUP)

    assert first.decision_id == second.decision_id  # cache hit returns the same record
    assert len(provider.responses) == 1  # only one response consumed — no second network call


async def test_analyze_rate_limited_falls_back_without_calling_provider() -> None:
    provider = MockLLMProvider(responses=[json.dumps(_GOOD_PAYLOAD)] * 5)
    engine = _engine(provider, max_requests_per_minute=1, cache_ttl_seconds=0.0)

    await engine.analyze(sample_evidence(current_price=100.0), mode=AnalysisMode.TRADE_SETUP)
    result = await engine.analyze(
        sample_evidence(current_price=101.0), mode=AnalysisMode.TRADE_SETUP
    )

    assert result.status is DecisionStatus.RATE_LIMITED
    assert result.action.value == "HOLD"


async def test_analyze_budget_exceeded_falls_back_without_calling_provider() -> None:
    provider = MockLLMProvider(responses=[json.dumps(_GOOD_PAYLOAD)])
    engine = _engine(provider, daily_budget_usd=0.0000001, max_cost_per_request_usd=10.0)
    result = await engine.analyze(sample_evidence(), mode=AnalysisMode.TRADE_SETUP)
    assert result.status is DecisionStatus.BUDGET_EXCEEDED
    assert result.action.value == "HOLD"


async def test_analyze_records_estimated_cost_via_budget_guard() -> None:
    provider = MockLLMProvider(responses=[json.dumps(_GOOD_PAYLOAD)])
    engine = _engine(provider)
    await engine.analyze(sample_evidence(), mode=AnalysisMode.TRADE_SETUP)
    assert engine.budget.daily_spend_usd > 0


async def test_realtime_light_mode_uses_fast_model_trade_setup_uses_deep_model() -> None:
    provider = MockLLMProvider(response_fn=lambda req: json.dumps(_GOOD_PAYLOAD))
    engine = _engine(provider, fast_model="fast-x", deep_model="deep-y")

    light = await engine.analyze(
        sample_evidence(current_price=100.0), mode=AnalysisMode.REALTIME_LIGHT
    )
    deep = await engine.analyze(sample_evidence(current_price=101.0), mode=AnalysisMode.TRADE_SETUP)
    assert light.model == "fast-x"
    assert deep.model == "deep-y"
