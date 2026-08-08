"""Concurrency tests (CLAUDE.md task 'Concurrency Testing' /
'Critical Capital Safety Test'): prove the capital ledger and the full
evaluate()+reserve cycle cannot double-spend under concurrent access.
"""

from __future__ import annotations

import threading
from datetime import timedelta

from app.domain.risk import RiskStatus
from app.risk import config as risk_config
from app.risk.pipeline import RiskEngine
from app.risk.state import CapitalLedger
from tests.fixtures.risk_helpers import EPOCH, make_context, make_signal


def test_capital_ledger_concurrent_reservations_never_exceed_total() -> None:
    ledger = CapitalLedger(10_000.0)
    results: list[str | None] = [None] * 50
    barrier = threading.Barrier(50)

    def worker(i: int) -> None:
        barrier.wait()
        results[i] = ledger.try_reserve(500.0)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(50)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    successful = [r for r in results if r is not None]
    assert len(successful) == 20  # exactly 10_000 / 500
    assert ledger.reserved() == 10_000.0
    assert ledger.available() == 0.0


def test_two_concurrent_8000_requests_against_10000_max_never_both_succeed_fully() -> None:
    """CRITICAL CAPITAL SAFETY TEST (task-specified scenario): configured
    max=10_000, two concurrent requests each wanting 8_000 -> combined
    approved capital must never exceed 10_000.

    Stop-loss/ATR-derived sizing is intentionally bypassed here (via
    `allow_missing_stop_loss` + no ATR) so the test isolates the capital
    ledger's own race behavior rather than the (even more conservative)
    risk-per-trade sizing that would otherwise dominate -- see
    `test_capital_ledger_concurrent_reservations_never_exceed_total` and
    `app/risk/position_sizing.py` for why risk-based sizing alone already
    keeps real trades well under this ceiling in practice.
    """
    cfg = risk_config.balanced(10_000.0, actor="test", reason="capital safety test").revise(
        actor="test",
        reason="isolate capital cap",
        max_per_trade_capital=10_000.0,
        max_portfolio_exposure_pct=0.95,
        max_single_asset_exposure_pct=0.6,
        max_open_positions=10,
        max_positions_per_asset=10,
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
            current_price=100.0,
            atr=None,
            atr_pct=None,
            recent_volume=10_000_000.0,
            allow_missing_stop_loss=True,
        )
        barrier.wait()
        decisions[i] = engine.evaluate(ctx)

    t1 = threading.Thread(target=worker, args=(0, "BTC/USDT"))
    t2 = threading.Thread(target=worker, args=(1, "ETH/USDT"))
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    total_approved_capital = sum(d.approved_capital for d in decisions)  # type: ignore[union-attr]
    assert total_approved_capital <= 10_000.0 + 1e-6
    # At least one must have been reduced or rejected -- both cannot fully win.
    statuses = [d.status for d in decisions]  # type: ignore[union-attr]
    assert RiskStatus.REDUCED in statuses or RiskStatus.REJECTED in statuses


def test_many_concurrent_evaluations_never_oversubscribe_capital() -> None:
    cfg = risk_config.balanced(10_000.0, actor="test", reason="stress").revise(
        actor="test",
        reason="isolate capital cap",
        max_per_trade_capital=10_000.0,
        max_portfolio_exposure_pct=0.95,
        max_single_asset_exposure_pct=0.6,
        max_open_positions=100,
        max_positions_per_asset=100,
        risk_per_trade_pct=0.05,
        min_seconds_between_orders=0.0,
        duplicate_window_seconds=0.0,
        cooldown_seconds_after_entry=0.0,
    )
    engine = RiskEngine(config=cfg)
    n = 30
    decisions: list[object] = [None] * n
    barrier = threading.Barrier(n)

    def worker(i: int) -> None:
        signal = make_signal(market=f"ASSET{i}/USDT", stop_loss=50.0, take_profit=200.0)
        ctx = make_context(
            signal=signal,
            requested_capital=1_000.0,
            current_price=100.0,
            as_of=EPOCH + timedelta(milliseconds=i),
            market_data_timestamp=EPOCH + timedelta(milliseconds=i),
            portfolio_state_timestamp=EPOCH + timedelta(milliseconds=i),
        )
        barrier.wait()
        decisions[i] = engine.evaluate(ctx)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    total_approved = sum(d.approved_capital for d in decisions)  # type: ignore[union-attr]
    assert total_approved <= 10_000.0 + 1e-6
    assert engine.state.capital.reserved() == total_approved
