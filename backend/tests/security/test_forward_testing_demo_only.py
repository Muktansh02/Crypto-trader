"""MANDATORY safety tests for Forward Testing / Paper Trading (repo Phase
11, task spec "LIVE SAFETY"/"CRITICAL SAFETY TEST"): proves the module
enforces DEMO-ONLY at multiple independent layers and cannot originate a
real order, mirroring `tests/security/test_orchestrator_demo_only.py`'s
pattern for `app/orchestrator/`.

1. `ForwardTestSessionConfig.mode` structurally rejects "live" at
   construction (pydantic `Literal["demo"]`) — the config itself cannot
   express a live configuration, before any runtime check is even reached.
2. `assert_forward_test_demo_only()` raises if `Settings.live_trading_enabled`
   is ever True — an independent, redundant check on top of (1).
3. `ForwardTestRunner.start()` calls it as its first statement.
4. Static import analysis (`app/forward_testing/security_guard.py`):
   no module under `app/forward_testing/` imports `app.exchanges.coindcx`
   or `app.execution.live_engine`, and no forbidden text pattern
   (`withdraw`, `withdrawal`, `wallet-send`) appears anywhere in the
   package's source.
5. Behavioral: a full session lifecycle never calls the shared HTTP
   transport (`AsyncHTTPClient.request`) — only the injected
   `ExchangeReadOnlyClient`/`MockExchangeProvider`.
"""

from __future__ import annotations

import ast
import inspect
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.forward_testing import runner as runner_module
from app.forward_testing import security_guard
from app.forward_testing.models import ForwardTestSessionConfig
from app.forward_testing.safety import LiveTradingAttemptedError, assert_forward_test_demo_only
from app.strategies.market_types import Timeframe


def _make_settings(**overrides) -> Settings:
    from cryptography.fernet import Fernet

    defaults = dict(
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        JWT_SECRET_KEY="test-secret",
        CREDENTIAL_VAULT_MASTER_KEY=Fernet.generate_key().decode(),
    )
    defaults.update(overrides)
    return Settings(**defaults)


# --- 1. Config cannot express a live configuration ------------------------


def test_config_rejects_live_mode_at_construction():
    with pytest.raises(ValidationError):
        ForwardTestSessionConfig(
            mode="live",  # type: ignore[arg-type]
            name="attempted live session",
            markets=("BTC-USDT",),
            timeframes=(Timeframe.H1,),
            strategy_ids=("trend-following",),
        )


def test_config_has_no_field_that_could_select_a_live_execution_path():
    fields = ForwardTestSessionConfig.model_fields
    forbidden_substrings = ("live", "real_money", "real_trading", "withdraw")
    for name in fields:
        if name == "mode":
            continue  # mode itself is checked above — the only field naming "live" at all
        assert not any(sub in name.lower() for sub in forbidden_substrings), name


# --- 2 + 3. assert_forward_test_demo_only ----------------------------------


def test_assert_forward_test_demo_only_passes_for_real_settings():
    settings = _make_settings()
    assert settings.live_trading_enabled is False
    assert_forward_test_demo_only(settings)  # must not raise


def test_assert_forward_test_demo_only_raises_if_hard_clamp_bypassed(monkeypatch):
    settings = _make_settings()
    monkeypatch.setattr(type(settings), "live_trading_enabled", property(lambda self: True))
    with pytest.raises(LiveTradingAttemptedError):
        assert_forward_test_demo_only(settings)


def test_runner_start_calls_the_guard_as_its_first_statement():
    source = inspect.getsource(runner_module.ForwardTestRunner.start)
    tree = ast.parse(source.strip())
    func_def = tree.body[0]
    assert isinstance(func_def, ast.AsyncFunctionDef)
    first_stmt = func_def.body[0]
    assert isinstance(first_stmt, ast.Expr)
    call = first_stmt.value
    assert isinstance(call, ast.Call)
    assert isinstance(call.func, ast.Name)
    assert call.func.id == "assert_forward_test_demo_only"


# --- 4. Static structural boundary ------------------------------------


def test_forward_testing_package_has_no_forbidden_imports():
    package_dir = Path(runner_module.__file__).parent
    violations = security_guard.assert_no_forbidden_imports(package_dir)
    assert not violations, "\n".join(str(v) for v in violations)


def test_forward_testing_package_has_no_forbidden_text():
    package_dir = Path(runner_module.__file__).parent
    hits = security_guard.find_forbidden_text(package_dir)
    assert not hits, hits


def test_readiness_package_has_no_forbidden_imports():
    from app.readiness import engine as readiness_engine_module

    package_dir = Path(readiness_engine_module.__file__).parent
    violations = security_guard.assert_no_forbidden_imports(package_dir)
    assert not violations, "\n".join(str(v) for v in violations)


# --- 5. Behavioral: full lifecycle never touches the live transport -------


@pytest.mark.asyncio
async def test_full_session_lifecycle_never_calls_the_shared_http_transport(monkeypatch, tmp_path):
    from cryptography.fernet import Fernet
    from fastapi.testclient import TestClient

    from app.core.config import get_settings
    from app.services.http_client import AsyncHTTPClient

    async def _raise_if_called(*_args, **_kwargs):
        raise AssertionError("AsyncHTTPClient.request was called — live network path reached")

    monkeypatch.setattr(AsyncHTTPClient, "request", _raise_if_called)
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path}/test.db")
    monkeypatch.setenv("JWT_SECRET_KEY", "test-secret")
    monkeypatch.setenv("CREDENTIAL_VAULT_MASTER_KEY", Fernet.generate_key().decode())
    get_settings.cache_clear()

    from app.exchanges.mock.provider import MockExchangeProvider

    class _TestMarketProvider(MockExchangeProvider):
        def __init__(self, *_args, **_kwargs):
            super().__init__(has_credentials=False)

        async def aclose(self) -> None:
            return None

    monkeypatch.setattr("app.main.CoinDCXProvider", _TestMarketProvider)

    from app.main import create_app

    app = create_app()
    with TestClient(app) as client:
        client.post(
            "/api/v1/auth/register",
            json={"email": "trader@example.com", "password": "correct-horse-battery"},
        )
        resp = client.post(
            "/api/v1/auth/login",
            json={"email": "trader@example.com", "password": "correct-horse-battery"},
        )
        client.headers.update({"Authorization": f"Bearer {resp.json()['access_token']}"})

        created = client.post(
            "/api/v1/forward-testing/sessions",
            json={
                "name": "Security Test Session",
                "markets": ["BTC-USDT"],
                "timeframes": ["1h"],
                "strategy_ids": ["trend-following"],
                "use_forecast": False,
                "use_ai_advisory": False,
            },
        ).json()
        assert created["status"] == "CREATED"

        started = client.post(f"/api/v1/forward-testing/sessions/{created['id']}/start").json()
        assert started["status"] == "RUNNING"

        stopped = client.post(f"/api/v1/forward-testing/sessions/{created['id']}/stop").json()
        assert stopped["status"] == "STOPPED"

    get_settings.cache_clear()
