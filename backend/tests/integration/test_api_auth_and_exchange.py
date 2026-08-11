from __future__ import annotations

import datetime as dt

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.domain.exchange import ExchangeAccount, ExchangeBalance, ExchangeConnectionStatus


class FakeCoinDCXProvider:
    """Stands in for the real CoinDCXProvider inside AccountSyncService so
    API-level tests never touch the network."""

    name = "coindcx"
    fail_auth = False

    def __init__(self, settings, *, api_key=None, api_secret=None, rate_limiters=None):
        self.api_key = api_key
        self.api_secret = api_secret

    async def get_account_info(self):
        if FakeCoinDCXProvider.fail_auth:
            from app.domain.errors import AuthenticationError

            raise AuthenticationError("bad credentials", exchange="coindcx")
        return ExchangeAccount(
            exchange="coindcx",
            account_id="acct-1",
            email="test@example.test",
            status="active",
            balances=[],
            synced_at=dt.datetime.now(dt.UTC),
        )

    async def get_balances(self):
        return [ExchangeBalance(currency="USDT", available=100, locked=0)]

    async def get_connection_status(self):
        return ExchangeConnectionStatus(exchange="coindcx", authenticated=True)

    async def aclose(self):
        pass


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path}/test.db")
    monkeypatch.setenv("JWT_SECRET_KEY", "test-secret")
    monkeypatch.setenv("CREDENTIAL_VAULT_MASTER_KEY", Fernet.generate_key().decode())
    get_settings.cache_clear()

    monkeypatch.setattr("app.services.account_sync_service.CoinDCXProvider", FakeCoinDCXProvider)
    FakeCoinDCXProvider.fail_auth = False

    from app.main import create_app

    app = create_app()

    # Schema is auto-created on lifespan startup for non-production
    # environments (see app/main.py) — runs on the TestClient's own portal
    # event loop, so no separate manual asyncio.run() schema setup is needed.
    with TestClient(app) as test_client:
        yield test_client

    get_settings.cache_clear()


@pytest.fixture
def authed_client(client):
    client.post(
        "/api/v1/auth/register",
        json={"email": "trader@example.com", "password": "correct-horse-battery"},
    )
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": "trader@example.com", "password": "correct-horse-battery"},
    )
    token = resp.json()["access_token"]
    client.headers.update({"Authorization": f"Bearer {token}"})
    return client


def test_register_and_login(authed_client):
    assert "Authorization" in authed_client.headers


def test_protected_endpoint_requires_auth(client):
    resp = client.get("/api/v1/exchange/status")
    assert resp.status_code == 401


def test_connect_verify_status_disconnect_flow(authed_client):
    resp = authed_client.post(
        "/api/v1/exchange/connect", json={"api_key": "k" * 10, "api_secret": "s" * 10}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["connected"] is True
    assert "k" * 10 not in resp.text  # plaintext secret never echoed back
    assert body["masked_api_key"].startswith("kkkk")

    resp = authed_client.post("/api/v1/exchange/verify")
    assert resp.status_code == 200
    assert resp.json()["verified"] is True

    resp = authed_client.get("/api/v1/exchange/status")
    assert resp.status_code == 200
    assert resp.json()["live_trading_enabled"] is False

    resp = authed_client.get("/api/v1/account/balances")
    assert resp.status_code == 200
    assert resp.json()["balances"][0]["currency"] == "USDT"

    resp = authed_client.delete("/api/v1/exchange/disconnect")
    assert resp.status_code == 200
    assert resp.json()["disconnected"] is True


def test_connect_with_bad_credentials_is_rejected_and_not_stored(authed_client):
    FakeCoinDCXProvider.fail_auth = True
    resp = authed_client.post(
        "/api/v1/exchange/connect", json={"api_key": "bad", "api_secret": "bad"}
    )
    assert resp.status_code == 401

    resp = authed_client.get("/api/v1/exchange/status")
    assert resp.json()["connection"]["authenticated"] is False


def test_no_live_order_placement_endpoints_exist(client):
    # Phase 5 legitimately adds *simulated* order-management endpoints under
    # /api/v1/demo/* (and /api/v1/backtests, /api/v1/replay/*, which drive
    # the same simulated engine) — see app/execution/demo_engine.py. The
    # Strategy & Signal Intelligence Engine also adds POST endpoints under
    # /api/v1/signals/*, /api/v1/regimes/*, and /api/v1/backtests/run — these
    # are stateless, in-memory computations only (see
    # tests/security/test_strategy_engine_isolation.py): no DB, no exchange
    # client, no order/credential access, so they're allowed here too. The
    # Forecasting layer's POST /api/v1/forecasting/forecast reads already-
    # stored candles and runs a model — no order/credential/exchange access
    # either (see tests/security/test_forecasting_isolation.py). This test's
    # job is narrower and still critical: no mutating endpoint may exist
    # ANYWHERE outside that simulated-only/computation-only allowlist plus
    # the pre-existing auth/exchange-connection endpoints. In particular, no
    # path under /api/v1/exchange/* (the only prefix wired to a real
    # ExchangeReadOnlyClient/CoinDCXProvider) may accept an order. See also
    # tests/security/test_no_live_execution.py for the engine-level proof.
    openapi = client.get("/openapi.json").json()
    paths = openapi["paths"]
    mutating_methods = {"post", "put", "patch"}
    allowed_mutating_paths = {
        "/api/v1/auth/register",
        "/api/v1/auth/login",
        "/api/v1/exchange/connect",
        "/api/v1/exchange/verify",
    }
    simulated_only_prefixes = (
        "/api/v1/demo/",
        "/api/v1/backtests",
        "/api/v1/replay/",
        "/api/v1/signals/",
        "/api/v1/regimes/",
        "/api/v1/forecasting/",
        # Risk Engine (merged from the phase-9-risk-engine branch, DECISIONS.md
        # ADR-030): config/profile/evaluate/circuit-breakers/kill-switch are all
        # in-memory bookkeeping on a RiskEngine that holds no exchange client and
        # cannot place an order — see tests/security/test_risk_bypass.py and
        # tests/security/test_risk_critical.py for the engine-level proof.
        "/api/v1/risk/",
        # AI Advisory (merged from the phase-8-llm-market-intelligence branch,
        # DECISIONS.md ADR-031): analyze/decisions are in-memory only, produce a
        # non-actionable LLMDecisionContext, and hold no exchange client — see
        # tests/security/test_ai_advisory_boundary.py for the engine-level proof.
        "/api/v1/ai/",
        # Autonomous Demo Trading Orchestrator (repo Phase 10): bot
        # start/pause/stop/emergency-stop only ever drive DemoAccountService
        # (never LiveExecutionEngine) via DecisionPipeline — see
        # tests/security/test_orchestrator_demo_only.py for the engine-level
        # proof, including a live-HTTP-transport monkeypatch behavioral test.
        "/api/v1/orchestrator/",
        # Forward Testing / Paper Trading (repo Phase 11): session
        # start/pause/resume/stop only ever drive DecisionPipeline ->
        # DemoAccountService (never LiveExecutionEngine/coindcx) — see
        # tests/security/test_forward_testing_demo_only.py for the
        # engine-level proof.
        "/api/v1/forward-testing/",
        # Research Lab (repo Phase 12 — Quantitative Research & Evaluation
        # Laboratory): experiments/compare only run historical backtests
        # through the same simulated DemoExecutionEngine as /api/v1/backtests
        # above, reading candles already stored in the DB — no exchange
        # client, no credential access, no live order path — see
        # tests/security/test_research_isolation.py for the package-level
        # proof.
        "/api/v1/research/",
    )

    for path, methods in paths.items():
        if (
            path.startswith("/api/v1/exchange/")
            or path.startswith("/api/v1/market/")
            or path.startswith("/api/v1/account/")
        ):
            segments = {seg.lower() for seg in path.split("/")}
            assert (
                "order" not in segments and "orders" not in segments
            ), f"unexpected order-management endpoint on the live exchange surface: {path}"

        for method in methods:
            if method.lower() not in mutating_methods:
                continue
            if path in allowed_mutating_paths:
                continue
            assert path.startswith(simulated_only_prefixes), (
                f"unexpected mutating endpoint outside the simulated-only surface: "
                f"{method.upper()} {path}"
            )
