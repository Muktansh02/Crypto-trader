"""Integration tests for the in-process AI Advisory API
(`app/api/v1/ai_router.py`) via FastAPI's TestClient.

No `LLM_OPENROUTER_API_KEY` is set in the test environment, so the default
engine uses `MockLLMProvider` — these tests exercise the real HTTP layer
with zero network access and zero cost.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def _evidence_payload(*, market: str = "BTCINR", current_price: float = 100.0) -> dict:
    freshness = {"timestamp": "2024-06-01T12:00:00Z", "source": "test", "max_age_seconds": 60}
    return {
        "timestamp": "2024-06-01T12:00:00Z",
        "market": market,
        "timeframe": "1h",
        "current_price": current_price,
        "price_freshness": freshness,
        "regime": "TRENDING_UP",
        "regime_freshness": freshness,
        "strategy_signals": [
            {
                "strategy_id": "trend-following",
                "strategy_version": "v1",
                "action": "BUY",
                "strength": 0.8,
                "confidence": 0.7,
                "reason": "EMA fast > EMA slow",
                "freshness": freshness,
            }
        ],
        "data_quality": "GOOD",
    }


def test_analyze_endpoint_returns_a_structured_decision():
    resp = client.post(
        "/api/v1/ai/analyze",
        json={"mode": "TRADE_SETUP", "evidence": _evidence_payload()},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["action"] in ("BUY", "SELL", "HOLD", "CLOSE")
    assert body["market"] == "BTCINR"
    assert "decision_id" in body
    assert body["model"]  # non-empty


def test_analyze_endpoint_rejects_malformed_evidence():
    payload = _evidence_payload()
    payload["current_price"] = -5.0
    resp = client.post("/api/v1/ai/analyze", json={"mode": "TRADE_SETUP", "evidence": payload})
    assert resp.status_code in (422,)


def test_decisions_list_and_inspector_roundtrip():
    resp = client.post(
        "/api/v1/ai/analyze", json={"mode": "TRADE_SETUP", "evidence": _evidence_payload()}
    )
    decision_id = resp.json()["decision_id"]

    listed = client.get("/api/v1/ai/decisions", params={"limit": 5})
    assert listed.status_code == 200
    assert any(d["decision_id"] == decision_id for d in listed.json())

    detail = client.get(f"/api/v1/ai/decisions/{decision_id}")
    assert detail.status_code == 200
    assert detail.json()["decision_id"] == decision_id


def test_decision_inspector_404_for_unknown_id():
    resp = client.get("/api/v1/ai/decisions/does-not-exist")
    assert resp.status_code == 404


def test_budget_status_endpoint_exposes_no_secret():
    resp = client.get("/api/v1/ai/budget")
    assert resp.status_code == 200
    body = resp.json()
    assert "daily_spend_usd" in body
    assert "api_key" not in str(body).lower()


def test_analyze_endpoint_never_returns_position_size_field():
    """Structural proof at the API boundary: the LLM layer's HTTP response
    has no position-size/order field — only advisory zones/assessment."""
    resp = client.post(
        "/api/v1/ai/analyze", json={"mode": "TRADE_SETUP", "evidence": _evidence_payload()}
    )
    body = resp.json()
    assert "position_size" not in body
    assert "order_id" not in body
    assert "quantity" not in body
