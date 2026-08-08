"""`LLMProvider` — the single abstraction every LLM call goes through.

Any concrete provider (OpenRouter, a future direct-Anthropic or direct-OpenAI
adapter, a mock for tests) implements this `Protocol`. Nothing outside
`app/ai_advisory/providers/` may construct provider-specific request/response
shapes — callers only ever see `LLMRequest`/`LLMResponse`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class LLMRequest:
    """A single structured-output completion request.

    `json_schema` is a JSON Schema `dict` the provider should enforce via
    its structured-output/JSON-mode feature where supported. Providers that
    cannot enforce it natively must still request JSON output via the
    prompt and rely on `app/ai_advisory/validator.py` to reject non-conforming
    responses — never guess at malformed output.
    """

    model: str
    system_prompt: str
    user_prompt: str
    json_schema: dict[str, Any]
    schema_name: str
    max_output_tokens: int = 1024
    temperature: float = 0.1
    timeout_seconds: float = 20.0


@dataclass(frozen=True)
class LLMResponse:
    """Raw provider output before validation.

    `content` is the raw text the model returned (expected to be a JSON
    document) — it is deliberately *not* parsed here. Parsing/validation is
    `app/ai_advisory/validator.py`'s job so every provider is validated
    identically.
    """

    content: str
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: float
    provider_name: str
    finish_reason: str = "stop"
    raw_metadata: dict[str, Any] = field(default_factory=dict)


class LLMProvider(Protocol):
    """Interface every provider adapter implements."""

    name: str

    async def complete(self, request: LLMRequest) -> LLMResponse:
        """Issue one completion request. Must raise a subclass of
        `app.ai_advisory.errors.ProviderError` on any failure — callers must
        never receive a partially-constructed or best-effort response."""
        ...
