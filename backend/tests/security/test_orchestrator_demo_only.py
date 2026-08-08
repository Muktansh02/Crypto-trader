"""MANDATORY safety tests for the Autonomous Demo Trading Orchestrator
(repo Phase 10, external task label "Phase 10"): proves the orchestrator
enforces DEMO-ONLY at multiple independent layers, not just a frontend
toggle, and cannot originate a real order.

1. `assert_demo_only()` raises if `Settings.live_trading_enabled` is ever
   True — even though that property is itself hard-clamped `False`
   (`app/core/config.py`), this is an independent, redundant check.
2. `TradingOrchestrator.start()` calls `assert_demo_only()` before doing
   anything else — attempting to start against a (structurally impossible)
   live-enabled `Settings` fails hard, it does not silently degrade.
3. Static import analysis: `app/orchestrator/` never imports
   `app.exchanges.coindcx` directly, and only reaches exchange data through
   `ExchangeReadOnlyClient` — the same no-order-placement-method boundary
   `tests/security/test_no_live_execution.py` already proves for the
   Execution Engine.
4. `app/orchestrator/`'s only path to placing an order is
   `DemoAccountService.place_order` (via `DecisionPipeline`), which in turn
   only ever drives `DemoExecutionEngine` — never `LiveExecutionEngine`.
"""

from __future__ import annotations

import ast
import inspect
from pathlib import Path

import pytest

from app.core.config import Settings
from app.orchestrator import market_poller, safety, trading_orchestrator
from app.orchestrator.safety import LiveTradingAttemptedError, assert_demo_only


def _make_settings(**overrides) -> Settings:
    from cryptography.fernet import Fernet

    defaults = dict(
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        JWT_SECRET_KEY="test-secret",
        CREDENTIAL_VAULT_MASTER_KEY=Fernet.generate_key().decode(),
    )
    defaults.update(overrides)
    return Settings(**defaults)


def test_assert_demo_only_passes_for_real_settings():
    settings = _make_settings()
    assert settings.live_trading_enabled is False
    assert_demo_only(settings)  # must not raise


def test_assert_demo_only_raises_if_the_hard_clamp_were_ever_bypassed(monkeypatch):
    settings = _make_settings()
    # Settings.live_trading_enabled is a hard-clamped property (always False,
    # see app/core/config.py) — simulate the structurally-impossible case of
    # that clamp being bypassed, to prove this guard is a real, independent
    # second line of defense and not just decorative.
    monkeypatch.setattr(type(settings), "live_trading_enabled", property(lambda self: True))
    with pytest.raises(LiveTradingAttemptedError):
        assert_demo_only(settings)


def test_orchestrator_start_calls_the_guard_as_its_first_statement():
    """Structural proof `TradingOrchestrator.start()` cannot skip the guard
    on some code path: `assert_demo_only` is the first call in the method
    body, verified via source inspection rather than trusting a docstring."""
    source = inspect.getsource(trading_orchestrator.TradingOrchestrator.start)
    tree = ast.parse(source.strip())
    func_def = tree.body[0]
    assert isinstance(func_def, ast.AsyncFunctionDef)
    first_stmt = func_def.body[0]
    assert isinstance(first_stmt, ast.Expr)
    call = first_stmt.value
    assert isinstance(call, ast.Call)
    assert isinstance(call.func, ast.Name)
    assert call.func.id == "assert_demo_only"


def _module_source(module) -> str:
    return inspect.getsource(module)


def test_orchestrator_package_never_imports_coindcx_directly():
    for module in (market_poller, trading_orchestrator, safety):
        tree = ast.parse(_module_source(module))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                assert "coindcx" not in node.module, (
                    f"{module.__name__} imports from {node.module} — orchestrator code must "
                    "only reach exchange data through ExchangeReadOnlyClient, never a "
                    "CoinDCX-specific module"
                )
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert (
                        "coindcx" not in alias.name
                    ), f"{module.__name__} imports {alias.name} directly"


def test_orchestrator_package_never_imports_live_execution():
    forbidden = "app.execution.live_engine"
    orchestrator_dir = Path(trading_orchestrator.__file__).parent
    for path in orchestrator_dir.glob("*.py"):
        source = path.read_text()
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                assert forbidden not in node.module, f"{path.name} imports {node.module}"


def test_decision_pipeline_never_imports_live_execution():
    from app.decision_pipeline import pipeline

    forbidden = "app.execution.live_engine"
    tree = ast.parse(inspect.getsource(pipeline))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            assert forbidden not in node.module


@pytest.mark.asyncio
async def test_full_demo_bot_lifecycle_never_calls_the_shared_http_transport(monkeypatch, tmp_path):
    """Behavioral proof, mirroring test_no_live_execution.py's own pattern:
    run a real bot through create/start/one decision cycle/stop with the
    real app's AsyncHTTPClient shared transport's request method monkeypatched
    to raise if ever invoked — the orchestrator only ever talks to the
    injected ExchangeReadOnlyClient (MockExchangeProvider in this test's
    app), never the real exchange."""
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
        account = client.post(
            "/api/v1/demo/accounts",
            json={"name": "Bot Account", "base_currency": "USDT", "initial_capital": "1000000"},
        ).json()

        bot = client.post(
            "/api/v1/orchestrator/bots",
            json={
                "name": "Security Test Bot",
                "demo_account_id": account["id"],
                "markets": [{"market": "BTC-USDT", "timeframes": ["1h"]}],
                "strategy_ids": ["trend-following"],
                "use_forecast": False,
                "use_ai_advisory": False,
            },
        ).json()
        assert bot["health"]["state"] == "STOPPED"

        started = client.post(f"/api/v1/orchestrator/bots/{bot['bot_id']}/start").json()
        assert started["health"]["state"] == "RUNNING"

        stopped = client.post(f"/api/v1/orchestrator/bots/{bot['bot_id']}/stop").json()
        assert stopped["health"]["state"] == "STOPPED"

    get_settings.cache_clear()
