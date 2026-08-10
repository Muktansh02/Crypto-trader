"""Builds the full object graph one `ForwardTestRunner` needs, from
`request.app.state` + a persisted `ForwardTestSession` row + its resolved
`ForwardTestSessionConfig`. The one seam both the API's "start a new
session" path and `recovery.py`'s "reattach an existing session after a
restart" path share, so the two can never construct a runner differently."""

from __future__ import annotations

import functools
import json
import subprocess
import uuid
from dataclasses import asdict

from fastapi import FastAPI

from app.ai_advisory.config import default_config as default_llm_config
from app.ai_advisory.engine import EngineDependencies, LLMIntelligenceEngine
from app.ai_advisory.providers.mock import MockLLMProvider
from app.ai_advisory.providers.openrouter import OpenRouterProvider
from app.db.models import User
from app.forward_testing.alerts import ForwardTestAlertService
from app.forward_testing.models import ForwardTestSessionConfig
from app.forward_testing.runner import ForwardTestRunner
from app.risk.config import RiskConfiguration
from app.risk.config import aggressive as risk_aggressive
from app.risk.config import balanced as risk_balanced
from app.risk.config import conservative as risk_conservative
from app.risk.pipeline import RiskEngine

_RISK_PROFILE_FACTORIES = {
    "conservative": risk_conservative,
    "balanced": risk_balanced,
    "aggressive": risk_aggressive,
}


@functools.lru_cache(maxsize=1)
def get_git_commit() -> str | None:
    try:
        result = subprocess.run(  # noqa: S603 - fixed argv, no user input
            ["git", "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if result.returncode == 0:
            return result.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def json_safe(obj) -> dict:
    """Best-effort JSON-safe serialization for an audit snapshot (Decimal/
    datetime/Enum fields via `default=str`) — not intended for round-trip
    reconstruction, only for an immutable, human-readable record."""
    return json.loads(json.dumps(obj, default=str))


def build_risk_configuration(config: ForwardTestSessionConfig) -> RiskConfiguration:
    factory = _RISK_PROFILE_FACTORIES[config.risk_profile]
    return factory(config.starting_capital, actor="forward_testing", reason="forward-test session")


def risk_configuration_snapshot(risk_config: RiskConfiguration) -> dict:
    return json_safe(asdict(risk_config))


def build_ai_engine(config: ForwardTestSessionConfig) -> LLMIntelligenceEngine | None:
    if not config.use_ai_advisory:
        return None
    llm_config = default_llm_config()
    llm_config = llm_config.model_copy(
        update={
            "max_requests_per_hour": config.llm_cost_control.max_calls_per_hour,
        }
    )
    provider = (
        OpenRouterProvider(config=llm_config)
        if llm_config.openrouter_api_key.get_secret_value()
        else MockLLMProvider()
    )
    return LLMIntelligenceEngine(EngineDependencies(provider=provider, config=llm_config))


def build_runner(
    app: FastAPI,
    *,
    session_id: uuid.UUID,
    config: ForwardTestSessionConfig,
    owner: User,
    demo_account_id: uuid.UUID,
) -> ForwardTestRunner:
    risk_config = build_risk_configuration(config)
    risk_engine = RiskEngine(config=risk_config)
    return ForwardTestRunner(
        session_id=session_id,
        config=config,
        settings=app.state.settings,
        session_factory=app.state.session_factory,
        demo_account_service=app.state.demo_account_service,
        risk_engine=risk_engine,
        market_client=app.state.market_client,
        owner=owner,
        demo_account_id=demo_account_id,
        forecasting_service=app.state.forecasting_service if config.use_forecast else None,
        ai_engine=build_ai_engine(config),
        alert_service=ForwardTestAlertService(),
        git_commit=get_git_commit(),
    )
