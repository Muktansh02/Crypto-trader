"""Configuration for the AI Advisory / LLM Market Intelligence layer.

Environment-variable driven (`pydantic-settings`), namespaced `LLM_*` per
`CLAUDE.md` §5 ("Config/env vars ... namespaced by concern"). No secret
value has a default other than empty string — see `SECURITY.md` §2/§9 and
`docs/llm-architecture.md` "Secret Management": the API key is read from
the environment only, is never logged, and is excluded from `repr()`/model
dumps via `SecretStr`.

Model-routing architecture (task requirement "MODEL SELECTION"): callers
never hardcode a model name. They ask for a *role* (`fast` or `deep`) via
`ModelRole`, and this config resolves that role to a concrete model id.
Defaults are documented and justified in `docs/llm-model-selection.md` and
are expected to be revisited periodically as provider catalogs change —
they are configuration, not load-bearing constants baked into prompts or
decision logic.
"""

from __future__ import annotations

from enum import Enum

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class ModelRole(str, Enum):
    """Which model tier a caller wants — never a literal model id."""

    FAST = "fast"
    DEEP = "deep"


class AnalysisMode(str, Enum):
    """The four analysis modes required by the task spec."""

    REALTIME_LIGHT = "REALTIME_LIGHT"
    TRADE_SETUP = "TRADE_SETUP"
    PERIODIC_DEEP = "PERIODIC_DEEP"
    POST_TRADE = "POST_TRADE"


#: Which model role each analysis mode uses by default. Trade-setup and deep
#: analysis get the stronger/deeper model; frequent light checks and
#: post-trade summaries use the cheap/fast one. Overridable via config.
DEFAULT_MODE_ROLE: dict[AnalysisMode, ModelRole] = {
    AnalysisMode.REALTIME_LIGHT: ModelRole.FAST,
    AnalysisMode.TRADE_SETUP: ModelRole.DEEP,
    AnalysisMode.PERIODIC_DEEP: ModelRole.DEEP,
    AnalysisMode.POST_TRADE: ModelRole.FAST,
}


class LLMAdvisoryConfig(BaseSettings):
    """All configuration for the AI Advisory layer.

    `LLM_ENABLED=false` (or a missing API key) must leave the rest of the
    platform fully functional — see `docs/llm-architecture.md` "Failure
    Behavior" and `DECISIONS.md` ADR-003.
    """

    model_config = SettingsConfigDict(env_prefix="LLM_", extra="ignore")

    enabled: bool = True

    # --- Provider selection -------------------------------------------------
    provider: str = "openrouter"
    openrouter_api_key: SecretStr = Field(default=SecretStr(""))
    openrouter_base_url: str = "https://openrouter.ai/api/v1"

    # --- Model routing (see docs/llm-model-selection.md for rationale) -----
    fast_model: str = "anthropic/claude-haiku-4.5"
    deep_model: str = "anthropic/claude-sonnet-5"

    # --- Request behavior -----------------------------------------------
    temperature: float = 0.1
    max_output_tokens: int = 1024
    timeout_seconds: float = 20.0
    max_retries: int = 2

    # --- Cost control (task requirement "BUDGET GUARD") ---------------------
    daily_budget_usd: float = 2.00
    monthly_budget_usd: float = 30.00
    max_cost_per_request_usd: float = 0.05
    max_requests_per_hour: int = 60

    # --- Rate limiting (task requirement "RATE LIMITING") -------------------
    max_requests_per_minute: int = 10
    max_concurrent_requests: int = 3

    # --- Caching --------------------------------------------------------
    cache_ttl_seconds: float = 120.0
    cache_max_entries: int = 512

    # --- Trigger thresholds (task requirement "TRIGGER SYSTEM") -------------
    periodic_deep_analysis_interval_seconds: float = 3600.0
    min_seconds_between_calls_per_market: float = 30.0
    volatility_change_trigger_pct: float = 25.0
    price_move_trigger_pct: float = 2.0

    # --- Fallback policy (task requirement "FAILURE MODE") -----------------
    fallback_action: str = "HOLD"

    # --- Observability ----------------------------------------------------
    debug_log_prompts: bool = False

    def model_role_for_mode(self, mode: AnalysisMode) -> ModelRole:
        return DEFAULT_MODE_ROLE[mode]

    def model_id_for_role(self, role: ModelRole) -> str:
        return self.fast_model if role is ModelRole.FAST else self.deep_model


def default_config() -> LLMAdvisoryConfig:
    """Construct config from the environment. Call sites should not cache
    this at import time so tests can freely override `LLM_*` env vars."""
    return LLMAdvisoryConfig()
