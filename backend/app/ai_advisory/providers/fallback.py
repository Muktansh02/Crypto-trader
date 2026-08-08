"""Optional primary/secondary provider fallback.

Task requirement ("PROVIDER FALLBACK"): if the primary provider fails, the
system *may* fall back to a secondary configured provider — but must not do
so unconditionally into something expensive. This wrapper only retries on
`ProviderUnavailableError`/`ProviderTimeoutError`/`ProviderRateLimitedError`
(transient/availability failures), never on `InvalidResponseError` or a
budget/rate-limit rejection raised by the engine layer — those are not
provider-availability problems and retrying them would just spend money
twice. The engine (`engine.py`) still applies the per-request cost ceiling
before *every* attempt, primary or secondary, so a fallback can never bypass
`max_cost_per_request_usd`.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.ai_advisory.errors import (
    ProviderRateLimitedError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from app.ai_advisory.providers.base import LLMProvider, LLMRequest, LLMResponse

_RETRYABLE = (ProviderUnavailableError, ProviderTimeoutError, ProviderRateLimitedError)


@dataclass
class FallbackProvider:
    """Tries `primary`; on a transient failure, tries `secondary` (if set)."""

    primary: LLMProvider
    secondary: LLMProvider | None = None
    name: str = "fallback"

    async def complete(self, request: LLMRequest) -> LLMResponse:
        try:
            return await self.primary.complete(request)
        except _RETRYABLE:
            if self.secondary is None:
                raise
            return await self.secondary.complete(request)
