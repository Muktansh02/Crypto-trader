from __future__ import annotations

import asyncio


def test_list_models_requires_auth(demo_client):
    resp = demo_client.get("/api/v1/forecasting/models")
    assert resp.status_code == 401


def test_list_models_includes_baselines(authed_demo_client):
    resp = authed_demo_client.get("/api/v1/forecasting/models")
    assert resp.status_code == 200
    body = resp.json()
    assert "baseline-naive" in body["available_model_ids"]
    assert "baseline-drift" in body["available_model_ids"]
    assert "baseline-moving-average" in body["available_model_ids"]
    assert "baseline-ses" in body["available_model_ids"]


def test_generate_forecast_with_no_data_returns_422(authed_demo_client):
    resp = authed_demo_client.post(
        "/api/v1/forecasting/forecast",
        json={"market": "DOES-NOT-EXIST", "exchange": "mock", "model_id": "baseline-naive"},
    )
    assert resp.status_code == 422


def test_generate_forecast_against_seeded_candles(authed_demo_client):
    from tests.integration.conftest import seed_candles

    app = authed_demo_client.app
    start, end = asyncio.run(seed_candles(app, symbol="BTC-USDT", interval="1h", count=100))

    resp = authed_demo_client.post(
        "/api/v1/forecasting/forecast",
        json={
            "market": "BTC-USDT",
            "exchange": "mock",
            "interval": "1h",
            "horizon": "1h",
            "model_id": "baseline-naive",
            "as_of": end.isoformat(),
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "success"
    assert body["model"]["model_id"] == "baseline-naive"
    assert len(body["steps"]) == 12
    assert body["direction"] in ("up", "down", "flat")


def test_recent_forecasts_reflects_generated_forecast(authed_demo_client):
    from tests.integration.conftest import seed_candles

    app = authed_demo_client.app
    _, end = asyncio.run(seed_candles(app, symbol="BTC-USDT", interval="1h", count=100))

    gen_resp = authed_demo_client.post(
        "/api/v1/forecasting/forecast",
        json={
            "market": "BTC-USDT",
            "exchange": "mock",
            "model_id": "baseline-naive",
            "as_of": end.isoformat(),
        },
    )
    assert gen_resp.status_code == 200
    forecast_id = gen_resp.json()["forecast_id"]

    list_resp = authed_demo_client.get("/api/v1/forecasting/forecasts/BTC-USDT")
    assert list_resp.status_code == 200
    ids = [row["forecast_id"] for row in list_resp.json()]
    assert forecast_id in ids


def test_forecasting_health_endpoint(authed_demo_client):
    from tests.integration.conftest import seed_candles

    app = authed_demo_client.app
    _, end = asyncio.run(seed_candles(app, symbol="BTC-USDT", interval="1h", count=100))
    authed_demo_client.post(
        "/api/v1/forecasting/forecast",
        json={
            "market": "BTC-USDT",
            "exchange": "mock",
            "model_id": "baseline-naive",
            "as_of": end.isoformat(),
        },
    )

    resp = authed_demo_client.get("/api/v1/forecasting/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["baseline-naive"]["forecast_count"] >= 1
    assert body["baseline-naive"]["healthy"] is True
