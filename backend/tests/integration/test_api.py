from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app
from tests.fixtures.sample_candles import trending_candles

client = TestClient(app)


def _candles_payload(candles):
    return [
        {
            "open_time": c.open_time.isoformat(),
            "close_time": c.close_time.isoformat(),
            "open": c.open,
            "high": c.high,
            "low": c.low,
            "close": c.close,
            "volume": c.volume,
        }
        for c in candles
    ]


def test_health():
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_list_strategies_returns_all_five_reference_strategies():
    resp = client.get("/api/v1/strategies")
    assert resp.status_code == 200
    ids = {s["strategy_id"] for s in resp.json()}
    assert ids == {"trend-following", "momentum", "mean-reversion", "breakout", "dca"}


def test_get_single_strategy_detail():
    resp = client.get("/api/v1/strategies/trend-following")
    assert resp.status_code == 200
    body = resp.json()
    assert body["strategy_version"] == "v1"
    assert any(p["name"] == "adx_threshold" for p in body["parameters"])


def test_get_unknown_strategy_returns_404():
    resp = client.get("/api/v1/strategies/does-not-exist")
    assert resp.status_code == 404


def test_generate_signal_endpoint():
    candles = trending_candles(150, drift_pct=1.5, volume=60, seed=3)
    resp = client.post(
        "/api/v1/signals/generate",
        params={"strategy_id": "trend-following"},
        json={"market": "BTCINR", "timeframe": "1h", "candles": _candles_payload(candles)},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["action"] in {"BUY", "SELL", "HOLD", "CLOSE"}
    assert body["reason"]


def test_detect_regime_endpoint():
    candles = trending_candles(120, drift_pct=1.2, volume=60, seed=6)
    resp = client.post(
        "/api/v1/regimes/detect",
        json={"market": "BTCINR", "timeframe": "1h", "candles": _candles_payload(candles)},
    )
    assert resp.status_code == 200
    assert resp.json()["regime"] in {
        "TRENDING_UP",
        "TRENDING_DOWN",
        "SIDEWAYS",
        "HIGH_VOLATILITY",
        "LOW_VOLATILITY",
        "UNKNOWN",
    }


def test_run_backtest_endpoint():
    candles = trending_candles(200, drift_pct=1.0, volume=80, seed=41)
    resp = client.post(
        "/api/v1/backtests/run",
        params={"strategy_id": "trend-following"},
        json={"market": "BTCINR", "timeframe": "1h", "candles": _candles_payload(candles)},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["mode"] == "BACKTEST"
    assert body["metrics"]["trade_count"] == body["trade_count"]
