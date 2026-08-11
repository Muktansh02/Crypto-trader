from __future__ import annotations

import asyncio


def test_run_experiment_persists_and_is_retrievable(authed_demo_client):
    from tests.integration.conftest import seed_candles

    app = authed_demo_client.app
    start, end = asyncio.run(seed_candles(app, symbol="BTC-USDT", interval="1h", count=48))

    body = {
        "experiment_id": "exp-api-smoke-1",
        "name": "API smoke test",
        "market_universe": ["BTC-USDT"],
        "timeframe": "1h",
        "exchange": "mock",
        "start": start.isoformat(),
        "end": end.isoformat(),
        "strategy": {"strategy_id": "baseline-no-trade", "parameters": {}},
        "risk": {"max_position_size_pct": "5", "max_capital_deployed_pct": "20"},
        "initial_capital": "100000",
        "variants": ["A_BASELINE"],
    }

    resp = authed_demo_client.post("/api/v1/research/experiments", json=body)
    assert resp.status_code == 201, resp.text
    payload = resp.json()
    assert payload["experiment"]["status"] in ("COMPLETED", "INSUFFICIENT_SAMPLE")
    assert payload["variants_run"] == ["A_BASELINE"]
    experiment_id = payload["experiment"]["id"]

    list_resp = authed_demo_client.get("/api/v1/research/experiments")
    assert list_resp.status_code == 200
    assert any(e["id"] == experiment_id for e in list_resp.json()["experiments"])

    detail_resp = authed_demo_client.get(f"/api/v1/research/experiments/{experiment_id}")
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert detail["config"]["experiment_id"] == "exp-api-smoke-1"
    assert len(detail["runs"]) == 1
    assert detail["runs"][0]["variant"] == "A_BASELINE"

    report_resp = authed_demo_client.get(
        f"/api/v1/research/experiments/{experiment_id}/report?format=json"
    )
    assert report_resp.status_code == 200
    report = report_resp.json()
    assert "executive_summary" in report
    assert "not a prediction" in report["executive_summary"].lower()


def test_run_experiment_with_overfitting_check_enabled(authed_demo_client):
    """Task spec §"Train / Validation / Test Separation": wiring smoke test
    — `overfitting_check.enabled=True` must run to completion and persist
    without error (the warning-emission logic itself is unit-tested in
    `tests/unit/research/test_warnings_engine.py`)."""
    from tests.integration.conftest import seed_candles

    app = authed_demo_client.app
    start, end = asyncio.run(seed_candles(app, symbol="BTC-USDT", interval="1h", count=150))

    body = {
        "experiment_id": "exp-overfitting-wiring-1",
        "name": "overfitting check wiring",
        "market_universe": ["BTC-USDT"],
        "timeframe": "1h",
        "exchange": "mock",
        "start": start.isoformat(),
        "end": end.isoformat(),
        "strategy": {"strategy_id": "baseline-no-trade", "parameters": {}},
        "risk": {"max_position_size_pct": "5", "max_capital_deployed_pct": "20"},
        "initial_capital": "100000",
        "variants": ["A_BASELINE"],
        "overfitting_check": {"enabled": True},
    }
    resp = authed_demo_client.post("/api/v1/research/experiments", json=body)
    assert resp.status_code == 201, resp.text
    assert resp.json()["experiment"]["status"] in ("COMPLETED", "INSUFFICIENT_SAMPLE")


def test_run_experiment_rejects_over_100pct_capital_deployment(authed_demo_client):
    body = {
        "experiment_id": "exp-api-smoke-2",
        "name": "should be rejected",
        "market_universe": ["BTC-USDT"],
        "timeframe": "1h",
        "start": "2025-01-01T00:00:00Z",
        "end": "2025-02-01T00:00:00Z",
        "strategy": {"strategy_id": "baseline-no-trade", "parameters": {}},
        "risk": {"max_capital_deployed_pct": "150"},
        "initial_capital": "100000",
        "variants": ["A_BASELINE"],
    }
    resp = authed_demo_client.post("/api/v1/research/experiments", json=body)
    assert resp.status_code == 422  # pydantic validation error on the request body
