"""CRITICAL AUDIT FINDING (Phase 14 system audit — see docs/system-audit.md
CRITICAL-1): the full `RiskEngine` (`app/risk/pipeline.py`, mounted at
`/api/v1/risk`) is a completely separate, disconnected instance from the
gate that `DemoExecutionEngine` actually consults on the order-placement
path (`BasicDemoRiskGate`, `app/risk/interface.py`, hardcoded fresh in
`DemoAccountService._risk_limits`, `app/services/demo_account_service.py`).

This is already documented as a known limitation in CLAUDE.md/RISK_ENGINE.md
/DECISIONS.md ADR-019/ADR-030 ("not yet wired in front of
DemoExecutionEngine"). This test turns that written-down limitation into a
concrete, reproducible, executable proof: tripping every safety control the
fuller `RiskEngine` exposes (kill switch, emergency stop) has **zero
effect** on whether a demo order is accepted, because the demo order path
never consults that engine at all.

Per RISK_ENGINE.md §1: "[the Risk Engine's] authority is strictly
one-directional: it can veto or shrink a proposed trade... The Risk
Engine's sole job is bounding the damage any accepted decision can do."
Today, for the ONLY order-placement path this repository has (Demo mode),
that job is not being done by this engine at all.

THIS TEST IS EXPECTED TO PASS TODAY (it documents the current, unsafe
state) and is EXPECTED TO START FAILING the moment a future Decision
Pipeline (ROADMAP.md Phase 10) unifies the two gates — at which point this
test file should be deleted/rewritten to assert the opposite (that the
kill switch DOES block demo orders), not silently adjusted to keep passing.
"""

from __future__ import annotations

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.api.v1.risk_router import get_engine, reset_engine_for_tests
from app.core.config import get_settings


@pytest.fixture
def demo_client(monkeypatch, tmp_path):
    from tests.integration.conftest import _TestMarketProvider

    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path}/test.db")
    monkeypatch.setenv("JWT_SECRET_KEY", "test-secret")
    monkeypatch.setenv("CREDENTIAL_VAULT_MASTER_KEY", Fernet.generate_key().decode())
    get_settings.cache_clear()
    monkeypatch.setattr("app.main.CoinDCXProvider", _TestMarketProvider)

    from app.main import create_app

    app = create_app()
    reset_engine_for_tests(None)
    with TestClient(app) as test_client:
        yield test_client
    reset_engine_for_tests(None)
    get_settings.cache_clear()


@pytest.fixture
def authed_demo_client(demo_client):
    demo_client.post(
        "/api/v1/auth/register",
        json={"email": "trader@example.com", "password": "correct-horse-battery"},
    )
    token = demo_client.post(
        "/api/v1/auth/login",
        json={"email": "trader@example.com", "password": "correct-horse-battery"},
    ).json()["access_token"]
    demo_client.headers.update({"Authorization": f"Bearer {token}"})
    return demo_client


def _create_demo_account(client) -> str:
    resp = client.post(
        "/api/v1/demo/accounts",
        json={"name": "Bypass Test", "base_currency": "USDT", "initial_capital": "1000000"},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


class TestRiskEngineKillSwitchDoesNotStopDemoOrders:
    def test_platform_wide_kill_switch_is_ignored_by_demo_order_placement(self, authed_demo_client):
        # Trip the platform-wide kill switch via the REAL, running
        # /api/v1/risk API — the same one an operator or a future
        # monitoring job would call in production.
        resp = authed_demo_client.post("/api/v1/risk/kill-switch", json={"enabled": True})
        assert resp.status_code == 200, resp.text
        assert authed_demo_client.get("/api/v1/risk/kill-switch").json()["enabled"] is True

        # Independently confirm the in-process RiskEngine singleton itself
        # rejects everything while the switch is on (proves the engine's
        # own logic works — isolates the finding to "not wired", not "the
        # engine is broken").
        from tests.fixtures.risk_helpers import make_context

        standalone_decision = get_engine().evaluate(make_context())
        assert standalone_decision.status.value == "REJECTED"

        # Now place a demo order through the real order-placement path
        # while the kill switch remains enabled.
        account_id = _create_demo_account(authed_demo_client)
        order_resp = authed_demo_client.post(
            f"/api/v1/demo/accounts/{account_id}/orders",
            json={
                "symbol": "BTC-USDT",
                "side": "buy",
                "order_type": "market",
                "quantity": "0.01",
            },
        )

        # CRITICAL FINDING: this succeeds. The platform-wide kill switch,
        # which RISK_ENGINE.md §6 requires to "immediately halt all new
        # order placement platform-wide, across all strategies and modes,"
        # has no effect on Demo mode order placement — the only mode that
        # can place orders today. If this assertion ever starts failing,
        # that means the gates have been unified; update this test's intent
        # (and docs/system-audit.md) accordingly instead of just adjusting
        # the assertion.
        assert order_resp.status_code == 201, (
            "If this now fails, the Risk Engine kill switch has been wired "
            "into the demo order path — great, but this test (and the "
            "CRITICAL finding in docs/system-audit.md) needs to be updated, "
            "not silently patched."
        )

    def test_emergency_stop_is_also_ignored_by_demo_order_placement(self, authed_demo_client):
        resp = authed_demo_client.post(
            "/api/v1/risk/emergency-stop",
            json={"activate": True, "actor": "audit-test", "reason": "audit-test"},
        )
        assert resp.status_code == 200, resp.text

        account_id = _create_demo_account(authed_demo_client)
        order_resp = authed_demo_client.post(
            f"/api/v1/demo/accounts/{account_id}/orders",
            json={
                "symbol": "BTC-USDT",
                "side": "buy",
                "order_type": "market",
                "quantity": "0.01",
            },
        )
        assert order_resp.status_code == 201, (
            "Emergency stop on the standalone RiskEngine has no effect on "
            "the demo order path — same CRITICAL finding as the kill-switch "
            "test above."
        )


class TestRiskRouterKillSwitchRequiresAuth:
    """Companion finding at the time `docs/system-audit.md` CRITICAL-2 was
    written: the endpoints used above to trip platform-wide safety controls
    required no authentication at all — anyone who could reach the API
    could flip them, not just an authorized operator. The six-branch
    consolidation merge (`DECISIONS.md` ADR-041) brought in a sibling
    branch's admin-auth fix for these exact endpoints (`DECISIONS.md`
    ADR-039) that CRITICAL-2's own branch never saw — this test now
    asserts the fixed, closed state instead of the vulnerability."""

    def test_kill_switch_endpoint_requires_auth(self, demo_client):
        # No Authorization header set on `demo_client` at all.
        resp = demo_client.post("/api/v1/risk/kill-switch", json={"enabled": True})
        assert resp.status_code == 401, (
            "kill-switch endpoint is a safety-critical, state-mutating "
            "control and must require authentication — CRITICAL-2 in "
            "docs/system-audit.md, closed by the admin-auth work merged in "
            "DECISIONS.md ADR-039/041"
        )
