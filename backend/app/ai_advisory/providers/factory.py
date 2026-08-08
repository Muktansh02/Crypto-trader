"""Resolves the configured provider by name — the only place that maps
`LLMAdvisoryConfig.provider` to a concrete adapter class.

Adding a future provider (e.g. a direct Anthropic or OpenAI adapter) means
adding one branch here; nothing else in `app/ai_advisory` changes.
"""

from __future__ import annotations

from app.ai_advisory.config import LLMAdvisoryConfig
from app.ai_advisory.providers.base import LLMProvider
from app.ai_advisory.providers.openrouter import OpenRouterProvider


def resolve_provider(config: LLMAdvisoryConfig) -> LLMProvider:
    if config.provider == "openrouter":
        return OpenRouterProvider(config=config)
    raise ValueError(f"unknown LLM provider {config.provider!r}")
