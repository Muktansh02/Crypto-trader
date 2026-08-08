from __future__ import annotations

import contextlib
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.api.v1.risk_router import reset_engine_for_tests
from app.main import app

# Entered (not `with`-scoped per-test) so the app's lifespan actually runs —
# needed now that some endpoints below require DB-backed auth
# (`get_current_user`, DECISIONS.md ADR-032), unlike when this module was
# first written and no endpoint here touched the database at all.
_client_stack = contextlib.ExitStack()
client: TestClient = _client_stack.enter_context(TestClient(app))

EPOCH = datetime(2024, 1, 1, 12, 0, tzinfo=UTC)


@pytest.fixture(scope="module", autouse=True)
def _authed() -> None:
    # Mutating risk endpoints (config/profile, circuit-breaker reset,
    # emergency-stop, kill-switch) require an authenticated caller as of
    # DECISIONS.md ADR-032 — register once and attach the bearer token to
    # every request this module's shared `client` makes (harmless for the
    # read-only endpoints, which stay unauthenticated).
    client.post(
        "/api/v1/auth/register",
        json={"email": "risk-admin@example.com", "password": "correct-horse-battery"},
    )
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": "risk-admin@example.com", "password": "correct-horse-battery"},
    )
    token = resp.json()["access_token"]
    client.headers.update({"Authorization": f"Bearer {token}"})


@pytest.fixture(autouse=True)
def _reset_engine():
    reset_engine_for_tests(None)
    yield
    reset_engine_for_tests(None)


def _signal_payload(**overrides: object) -> dict[str, object]:
    payload = {
        "market": "BTC/USDT",
        "timeframe": "1h",
        "strategy_id": "trend-following",
        "strategy_version": "v1",
        "action": "BUY",
        "strength": 0.8,
        "confidence": 0.8,
        "stop_loss": 95.0,
        "take_profit": 110.0,
        "regime": "TRENDING_UP",
        "reason": "unit test",
        "timestamp": EPOCH.isoformat(),
        "data_timestamp": EPOCH.isoformat(),
    }
    payload.update(overrides)
    return payload


def _evaluate_payload(**overrides: object) -> dict[str, object]:
    payload = {
        "as_of": EPOCH.isoformat(),
        "strategy_id": "trend-following",
        "signal": _signal_payload(),
        "position": {
            "market": "BTC/USDT",
            "side": "FLAT",
            "quantity": 0.0,
            "allocated_fraction": 0.0,
        },
        "current_price": 100.0,
        "recent_volume": 1_000_000.0,
        "spread_pct": 0.05,
        "atr": 1.5,
        "atr_pct": 1.5,
        "market_data_timestamp": EPOCH.isoformat(),
        "portfolio_state_timestamp": EPOCH.isoformat(),
    }
    payload.update(overrides)
    return payload


def test_health() -> None:
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200


def test_get_default_config() -> None:
    resp = client.get("/api/v1/risk/config")
    assert resp.status_code == 200
    body = resp.json()
    assert body["profile"] == "CONSERVATIVE"
    assert body["max_total_trading_capital"] == 100_000.0


def test_set_profile_updates_config() -> None:
    resp = client.post(
        "/api/v1/risk/config/profile",
        json={
            "profile": "AGGRESSIVE",
            "total_capital": 50_000.0,
            "actor": "admin",
            "reason": "test",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["profile"] == "AGGRESSIVE"
    assert body["max_total_trading_capital"] == 50_000.0
    assert body["version"] == 2


def test_evaluate_approves_a_reasonable_buy() -> None:
    resp = client.post("/api/v1/risk/evaluate", json=_evaluate_payload())
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] in ("APPROVED", "REDUCED")
    assert body["approved_capital"] <= body["requested_capital"]


def test_evaluate_rejects_missing_stop_loss() -> None:
    payload = _evaluate_payload(signal=_signal_payload(stop_loss=None, take_profit=None))
    resp = client.post("/api/v1/risk/evaluate", json=payload)
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "REJECTED"
    assert any(r["rule_id"] == "STOP_LOSS_REQUIRED" for r in body["triggered_rules"])


def test_exposure_endpoint_reflects_reservations() -> None:
    client.post("/api/v1/risk/evaluate", json=_evaluate_payload())
    resp = client.get("/api/v1/risk/exposure")
    assert resp.status_code == 200
    body = resp.json()
    assert body["reserved_capital"] >= 0.0


def test_emergency_stop_activate_and_deactivate() -> None:
    resp = client.post(
        "/api/v1/risk/emergency-stop",
        json={"activate": True, "actor": "admin", "reason": "incident"},
    )
    assert resp.status_code == 200
    assert resp.json()["active"] is True

    blocked = client.post("/api/v1/risk/evaluate", json=_evaluate_payload())
    assert blocked.json()["status"] == "REJECTED"

    resp2 = client.post(
        "/api/v1/risk/emergency-stop",
        json={"activate": False, "actor": "admin", "reason": "resolved"},
    )
    assert resp2.json()["active"] is False


def test_kill_switch_toggle() -> None:
    resp = client.post("/api/v1/risk/kill-switch", json={"enabled": True})
    assert resp.json()["enabled"] is True
    blocked = client.post("/api/v1/risk/evaluate", json=_evaluate_payload())
    assert blocked.json()["status"] == "REJECTED"
    resp2 = client.post("/api/v1/risk/kill-switch", json={"enabled": False})
    assert resp2.json()["enabled"] is False


def test_circuit_breakers_listing() -> None:
    resp = client.get("/api/v1/risk/circuit-breakers")
    assert resp.status_code == 200
    breaker_types = {b["breaker_type"] for b in resp.json()}
    assert "DAILY_LOSS" in breaker_types
    assert "MAX_DRAWDOWN" in breaker_types


def test_decisions_audit_log_endpoint() -> None:
    client.post("/api/v1/risk/evaluate", json=_evaluate_payload())
    resp = client.get("/api/v1/risk/events/decisions")
    assert resp.status_code == 200
    assert len(resp.json()) >= 1


def test_rejected_trade_explorer_endpoint() -> None:
    payload = _evaluate_payload(signal=_signal_payload(stop_loss=None, take_profit=None))
    client.post("/api/v1/risk/evaluate", json=payload)
    resp = client.get("/api/v1/risk/events/rejected")
    assert resp.status_code == 200
    body = resp.json()
    assert len(body) >= 1
    assert body[-1]["status"] == "REJECTED"


# --- admin-auth enforcement (DECISIONS.md ADR-032) --------------------------
#
# `_authed` above attaches a bearer token to the shared `client` for every
# other test in this module; these tests instead use an *unauthenticated*
# TestClient against the same running `app` to prove the mutating endpoints
# actually reject anonymous callers rather than merely happening to work
# when a token is present.
_anon_client = TestClient(app)


def test_set_profile_requires_auth() -> None:
    resp = _anon_client.post(
        "/api/v1/risk/config/profile",
        json={"profile": "AGGRESSIVE", "total_capital": 50_000.0, "actor": "x", "reason": "x"},
    )
    assert resp.status_code == 401


def test_emergency_stop_requires_auth() -> None:
    resp = _anon_client.post(
        "/api/v1/risk/emergency-stop", json={"activate": True, "actor": "x", "reason": "x"}
    )
    assert resp.status_code == 401


def test_kill_switch_requires_auth() -> None:
    resp = _anon_client.post("/api/v1/risk/kill-switch", json={"enabled": True})
    assert resp.status_code == 401


def test_circuit_breaker_reset_requires_auth() -> None:
    resp = _anon_client.post("/api/v1/risk/circuit-breakers/DAILY_LOSS/reset", json={"reason": "x"})
    assert resp.status_code == 401


def test_drawdown_reset_requires_auth() -> None:
    resp = _anon_client.post("/api/v1/risk/drawdown/reset", params={"actor": "x", "reason": "x"})
    assert resp.status_code == 401


def test_read_only_endpoints_remain_unauthenticated() -> None:
    # Observability endpoints intentionally stay open — see risk_router.py's
    # module docstring for the reasoning.
    assert _anon_client.get("/api/v1/risk/config").status_code == 200
    assert _anon_client.get("/api/v1/risk/exposure").status_code == 200
    assert _anon_client.get("/api/v1/risk/circuit-breakers").status_code == 200
