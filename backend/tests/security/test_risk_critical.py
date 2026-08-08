"""The CRITICAL tests named explicitly in the Phase 9 task instructions.
Each test here maps 1:1 to a named scenario so it's auditable independent of
the broader pipeline test suite (`tests/integration/test_risk_pipeline.py`).
"""

from __future__ import annotations

import threading

from app.domain.risk import RiskStatus
from app.risk import config as risk_config
from app.risk.pipeline import RiskEngine
from tests.fixtures.risk_helpers import EPOCH, make_context, make_signal


def test_critical_capital_safety_single_request_capped() -> None:
    """Configured capital limit = 10,000; attempted allocation = 20,000 ->
    maximum allowed allocation <= 10,000."""
    cfg = risk_config.balanced(10_000.0, actor="test", reason="critical capital test").revise(
        actor="test", reason="isolate cap", max_per_trade_capital=10_000.0, stop_loss_required=False
    )
    engine = RiskEngine(config=cfg)
    signal = make_signal(stop_loss=None, take_profit=None, confidence=1.0)
    ctx = make_context(
        signal=signal,
        requested_capital=20_000.0,
        allow_missing_stop_loss=True,
        atr=None,
        atr_pct=None,
    )
    decision = engine.evaluate(ctx)
    assert decision.approved_capital <= 10_000.0


def test_critical_capital_safety_concurrent_requests_capped() -> None:
    """Two concurrent 8,000 requests against a 10,000 maximum -> combined
    approved capital <= 10,000."""
    cfg = risk_config.balanced(10_000.0, actor="test", reason="critical capital test").revise(
        actor="test",
        reason="isolate cap",
        max_per_trade_capital=10_000.0,
        max_portfolio_exposure_pct=0.95,
        max_single_asset_exposure_pct=0.6,
        min_seconds_between_orders=0.0,
        duplicate_window_seconds=0.0,
        cooldown_seconds_after_entry=0.0,
        stop_loss_required=False,
    )
    engine = RiskEngine(config=cfg)
    barrier = threading.Barrier(2)
    decisions: list[object] = [None, None]

    def worker(i: int, market: str) -> None:
        signal = make_signal(market=market, stop_loss=None, take_profit=None, confidence=1.0)
        ctx = make_context(
            signal=signal,
            requested_capital=8_000.0,
            atr=None,
            atr_pct=None,
            allow_missing_stop_loss=True,
        )
        barrier.wait()
        decisions[i] = engine.evaluate(ctx)

    threads = [
        threading.Thread(target=worker, args=(0, "BTC/USDT")),
        threading.Thread(target=worker, args=(1, "ETH/USDT")),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    total = sum(d.approved_capital for d in decisions)  # type: ignore[union-attr]
    assert total <= 10_000.0 + 1e-6


def test_critical_drawdown_halt() -> None:
    """Peak equity 100,000; max drawdown 10%; equity drops to 90,000 -> new
    trades rejected."""
    cfg = risk_config.balanced(100_000.0, actor="test", reason="critical drawdown test").revise(
        actor="test", reason="isolate drawdown", max_drawdown_pct=0.10
    )
    engine = RiskEngine(config=cfg)
    engine.update_equity(100_000.0, at=EPOCH)
    engine.update_equity(90_000.0, at=EPOCH)  # exactly 10% -> halt
    decision = engine.evaluate(make_context())
    assert decision.status is RiskStatus.REJECTED


def test_critical_daily_loss_halt() -> None:
    """Daily loss limit 2,000; realized loss 2,001 -> new trades rejected."""
    cfg = risk_config.balanced(100_000.0, actor="test", reason="critical daily loss test").revise(
        actor="test", reason="isolate daily loss", max_daily_loss=2_000.0
    )
    engine = RiskEngine(config=cfg)
    engine.record_exit(
        market="BTC/USDT", strategy_id="s1", exit_notional=0.0, realized_pnl=-2_001.0, at=EPOCH
    )
    decision = engine.evaluate(make_context())
    assert decision.status is RiskStatus.REJECTED


def test_critical_stop_loss_required() -> None:
    """Autonomous trade proposal without a valid stop -> REJECTED unless
    explicitly configured otherwise."""
    cfg = risk_config.balanced(100_000.0, actor="test", reason="critical stop-loss test")
    assert cfg.stop_loss_required is True
    engine = RiskEngine(config=cfg)
    signal = make_signal(stop_loss=None, take_profit=None)
    decision = engine.evaluate(make_context(signal=signal))
    assert decision.status is RiskStatus.REJECTED
    assert any(r.rule_id == "STOP_LOSS_REQUIRED" for r in decision.triggered_rules)


def test_critical_live_safety() -> None:
    """The Risk Engine cannot activate live trading, cannot access live
    exchange credentials, and only returns decisions/orders (never places
    one) to whatever future execution interface consumes them."""
    assert risk_config.LIVE_TRADING_ENABLED is False
    assert risk_config.DEMO_ONLY is True

    engine = RiskEngine(config=risk_config.default_safe(10_000.0))
    assert engine.is_demo_only is True

    # No credential-shaped attribute exists anywhere on the engine or its
    # config -- see tests/security/test_risk_bypass.py for the exhaustive
    # field-level check; this is the smoke-level guarantee.
    for attr_name in dir(engine):
        assert "credential" not in attr_name.lower()
        assert "api_key" not in attr_name.lower()
        assert "api_secret" not in attr_name.lower()

    # The engine has no method whose name suggests placing a live order.
    forbidden_substrings = ("place_order", "submit_order", "send_order", "live_trade")
    for attr_name in dir(engine):
        lowered = attr_name.lower()
        assert not any(f in lowered for f in forbidden_substrings)
