"""OpenRouter provider adapter (OpenAI-compatible chat-completions API).

Isolated exactly as the task requires: this is the only module that knows
OpenRouter's request/response shape or reads `LLM_OPENROUTER_API_KEY`. The
key is read once at construction from `LLMAdvisoryConfig` (itself sourced
from the environment — see `config.py`), attached only to the outgoing
`Authorization` header, never logged, never included in any exception
message, and never returned to a caller.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import httpx

from app.ai_advisory.config import LLMAdvisoryConfig
from app.ai_advisory.errors import (
    EmptyResponseError,
    ModelUnavailableError,
    ProviderRateLimitedError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from app.ai_advisory.providers.base import LLMRequest, LLMResponse


@dataclass
class OpenRouterProvider:
    """Adapter for https://openrouter.ai (OpenAI-compatible `/chat/completions`)."""

    config: LLMAdvisoryConfig
    name: str = "openrouter"

    async def complete(self, request: LLMRequest) -> LLMResponse:
        api_key = self.config.openrouter_api_key.get_secret_value()
        if not api_key:
            raise ProviderUnavailableError(
                "LLM_OPENROUTER_API_KEY is not configured; cannot call OpenRouter"
            )

        payload = {
            "model": request.model,
            "temperature": request.temperature,
            "max_tokens": request.max_output_tokens,
            "messages": [
                {"role": "system", "content": request.system_prompt},
                {"role": "user", "content": request.user_prompt},
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": request.schema_name,
                    "strict": True,
                    "schema": request.json_schema,
                },
            },
        }
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            # Required/recommended attribution headers per OpenRouter docs —
            # no user-identifying or credential data.
            "HTTP-Referer": "https://github.com/muktansh02/crypto-trader",
            "X-Title": "crypto-trader-ai-advisory",
        }

        started = time.monotonic()
        try:
            async with httpx.AsyncClient(timeout=request.timeout_seconds) as client:
                resp = await client.post(
                    f"{self.config.openrouter_base_url}/chat/completions",
                    headers=headers,
                    json=payload,
                )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(f"OpenRouter request timed out: {exc}") from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(f"OpenRouter request failed: {exc}") from exc
        latency_ms = (time.monotonic() - started) * 1000

        if resp.status_code == 429:
            raise ProviderRateLimitedError("OpenRouter rate-limited this request")
        if resp.status_code == 404:
            raise ModelUnavailableError(f"model {request.model!r} not available on OpenRouter")
        if resp.status_code >= 500:
            raise ProviderUnavailableError(f"OpenRouter server error: HTTP {resp.status_code}")
        if resp.status_code >= 400:
            # Never include the request body (may embed evidence) or headers
            # (carries the API key) in the error message.
            raise ProviderUnavailableError(
                f"OpenRouter rejected the request: HTTP {resp.status_code}"
            )

        data = resp.json()
        choices = data.get("choices") or []
        if not choices:
            raise EmptyResponseError("OpenRouter response had no choices")
        message = choices[0].get("message") or {}
        content = message.get("content") or ""
        if not content.strip():
            raise EmptyResponseError("OpenRouter response content was empty")

        usage = data.get("usage") or {}
        return LLMResponse(
            content=content,
            model=data.get("model", request.model),
            input_tokens=int(usage.get("prompt_tokens", 0)),
            output_tokens=int(usage.get("completion_tokens", 0)),
            latency_ms=latency_ms,
            provider_name=self.name,
            finish_reason=choices[0].get("finish_reason", "stop"),
        )
