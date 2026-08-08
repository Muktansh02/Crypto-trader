"""Exception hierarchy for the AI Advisory layer.

Every failure mode the module can hit is a distinct, catchable type so the
engine (`engine.py`) can implement the mandatory fallback policy in
`ARCHITECTURE.md` §9.4 / `docs/llm-architecture.md` "Failure Behavior":
any of these must degrade to "no LLM opinion", never to a guess and never
by blocking the deterministic Strategy Engine.
"""

from __future__ import annotations


class AIAdvisoryError(Exception):
    """Base class for all AI Advisory layer errors."""


class ProviderError(AIAdvisoryError):
    """Base class for LLM provider-level failures."""


class ProviderTimeoutError(ProviderError):
    """The provider did not respond within the configured timeout."""


class ProviderUnavailableError(ProviderError):
    """The provider is unreachable, returned a 5xx, or a connection error occurred."""


class ProviderRateLimitedError(ProviderError):
    """The provider itself returned a rate-limit response (HTTP 429)."""


class ModelUnavailableError(ProviderError):
    """The requested model is not available/deployed on the provider."""


class EmptyResponseError(ProviderError):
    """The provider returned an empty or whitespace-only completion."""


class InvalidResponseError(AIAdvisoryError):
    """The provider's response failed JSON/schema/enum/numeric validation.

    Per the task's "LLM Response Validation" requirement: invalid responses
    are rejected outright, never guessed at or partially parsed.
    """


class RateLimitExceededError(AIAdvisoryError):
    """A local (platform-side) per-minute/hour/concurrency limit was hit."""


class BudgetExceededError(AIAdvisoryError):
    """A configured daily/monthly/per-request cost limit was hit."""


class EvidenceValidationError(AIAdvisoryError):
    """The evidence packet handed to the engine is malformed or insufficient."""
