from __future__ import annotations

import json

import pytest

from app.ai_advisory.errors import (
    EmptyResponseError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from app.ai_advisory.providers.base import LLMRequest
from app.ai_advisory.providers.mock import (
    MockLLMProvider,
    timeout_provider,
    unavailable_provider,
)
from app.ai_advisory.validator import validate_decision_payload
from tests.fixtures.sample_evidence import sample_evidence


def _request(schema_name: str = "decision-analysis-v1") -> LLMRequest:
    return LLMRequest(
        model="m",
        system_prompt="sys",
        user_prompt="user",
        json_schema={},
        schema_name=schema_name,
    )


@pytest.mark.asyncio
async def test_mock_provider_default_response_is_a_safe_hold() -> None:
    provider = MockLLMProvider()
    response = await provider.complete(_request())
    payload = json.loads(response.content)
    assert payload["action"] == "HOLD"
    assert payload["data_quality"] == "INSUFFICIENT"


@pytest.mark.asyncio
async def test_mock_provider_default_response_passes_real_schema_validation() -> None:
    """Regression guard: the default fallback payload must itself be a
    schema-valid `LLMRawDecision`, not merely resemble one. A prior version
    of this default used `DecisionQuality`'s "INSUFFICIENT_DATA" instead of
    the schema's `DataQualityStatus` "INSUFFICIENT", which silently turned
    the "safe default" path into a REJECTED_INVALID_SCHEMA result — only
    caught by manually exercising the API, not by the narrower dict-shape
    assertion above."""
    provider = MockLLMProvider()
    response = await provider.complete(_request())
    decision = validate_decision_payload(response.content, evidence=sample_evidence())
    assert decision.action.value == "HOLD"


@pytest.mark.asyncio
async def test_mock_provider_consumes_queued_responses_fifo() -> None:
    provider = MockLLMProvider(responses=["first", "second"])
    r1 = await provider.complete(_request())
    r2 = await provider.complete(_request())
    assert r1.content == "first"
    assert r2.content == "second"


@pytest.mark.asyncio
async def test_mock_provider_response_fn_takes_priority() -> None:
    provider = MockLLMProvider(responses=["ignored"], response_fn=lambda req: f"model={req.model}")
    response = await provider.complete(_request())
    assert response.content == "model=m"


@pytest.mark.asyncio
async def test_mock_provider_rejects_empty_response() -> None:
    provider = MockLLMProvider(responses=["   "])
    with pytest.raises(EmptyResponseError):
        await provider.complete(_request())


@pytest.mark.asyncio
async def test_timeout_provider_raises_timeout_error() -> None:
    with pytest.raises(ProviderTimeoutError):
        await timeout_provider().complete(_request())


@pytest.mark.asyncio
async def test_unavailable_provider_raises_unavailable_error() -> None:
    with pytest.raises(ProviderUnavailableError):
        await unavailable_provider().complete(_request())


@pytest.mark.asyncio
async def test_mock_provider_reports_token_estimates() -> None:
    provider = MockLLMProvider()
    response = await provider.complete(_request())
    assert response.input_tokens > 0
    assert response.output_tokens > 0
