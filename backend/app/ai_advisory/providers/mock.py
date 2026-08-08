"""Deterministic, offline provider used by tests and local/demo runs that
have no `LLM_OPENROUTER_API_KEY` configured.

This is not a "fake it till you make it" stand-in for a real model — it
never fabricates a trading opinion. Its default behavior is a conservative,
schema-conforming HOLD response with `UNKNOWN` fields wherever it would
otherwise have to guess (per the task's hallucination-defense requirement).
Tests override `responses`/`response_fn` to exercise specific scenarios
(malformed JSON, injected instructions in the prompt, timeouts, etc.)
without any network access — required by `SECURITY.md` §5 ("no disabling of
certificate verification anywhere in the codebase, including tests (use
mocked adapters instead)").
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field

from app.ai_advisory.errors import (
    EmptyResponseError,
    ModelUnavailableError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from app.ai_advisory.providers.base import LLMRequest, LLMResponse


def _default_hold_payload(schema_name: str) -> dict[str, object]:
    if schema_name == "decision-analysis-v1":
        return {
            "action": "HOLD",
            "analysis_confidence": 0.0,
            "expected_direction": "UNKNOWN",
            "supporting_evidence": [],
            "contradicting_evidence": [],
            "market_regime_assessment": "UNKNOWN",
            "forecast_assessment": "UNKNOWN",
            "strategy_assessment": "UNKNOWN",
            "risk_observations": [],
            "recommended_entry_zone": None,
            "recommended_stop_zone": None,
            "recommended_take_profit_zone": None,
            "recommended_holding_period": "UNKNOWN",
            "reasoning_summary": (
                "Mock provider default: insufficient evidence, defaulting to HOLD."
            ),
            "uncertainty": 1.0,
            "warnings": ["mock-provider-default-response"],
            "data_quality": "INSUFFICIENT",
        }
    if schema_name == "post-trade-analysis-v1":
        return {
            "consistent_with_evidence": "UNKNOWN",
            "misleading_evidence": [],
            "missing_evidence": [],
            "summary": "Mock provider default: no post-trade opinion formed.",
        }
    return {
        "summary": "Mock provider default response.",
        "warnings": ["mock-provider-default-response"],
    }


@dataclass
class MockLLMProvider:
    """In-memory provider. `responses` is consumed FIFO; `response_fn`, if
    set, takes priority and is called with the request for each `complete`.
    """

    name: str = "mock"
    responses: list[str] = field(default_factory=list)
    response_fn: Callable[[LLMRequest], str] | None = None
    raise_error: Exception | None = None
    latency_ms: float = 5.0

    async def complete(self, request: LLMRequest) -> LLMResponse:
        if self.raise_error is not None:
            raise self.raise_error

        if self.response_fn is not None:
            content = self.response_fn(request)
        elif self.responses:
            content = self.responses.pop(0)
        else:
            content = json.dumps(_default_hold_payload(request.schema_name))

        if not content or not content.strip():
            raise EmptyResponseError("mock provider produced an empty response")

        return LLMResponse(
            content=content,
            model=request.model,
            input_tokens=_estimate_tokens(request.system_prompt + request.user_prompt),
            output_tokens=_estimate_tokens(content),
            latency_ms=self.latency_ms,
            provider_name=self.name,
        )


def _estimate_tokens(text: str) -> int:
    # Rough, provider-agnostic estimate (~4 chars/token); good enough for
    # cost-tracking tests. Real providers report actual usage.
    return max(1, len(text) // 4)


def timeout_provider() -> MockLLMProvider:
    return MockLLMProvider(raise_error=ProviderTimeoutError("mock timeout"))


def unavailable_provider() -> MockLLMProvider:
    return MockLLMProvider(raise_error=ProviderUnavailableError("mock provider unavailable"))


def model_unavailable_provider() -> MockLLMProvider:
    return MockLLMProvider(raise_error=ModelUnavailableError("mock model unavailable"))
