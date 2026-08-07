from __future__ import annotations

import datetime as dt

import pytest

from app.domain.market import OrderBook, OrderBookLevel
from app.services.orderbook_manager import OrderBookStateManager, OrderBookSyncState

EX = "coindcx"
SYM = "BTC-INR"


def _book(bids, asks, *, sequence=1, ts=None, is_snapshot=True):
    return OrderBook(
        exchange=EX,
        symbol=SYM,
        bids=[OrderBookLevel(price=p, quantity=q) for p, q in bids],
        asks=[OrderBookLevel(price=p, quantity=q) for p, q in asks],
        timestamp=ts or dt.datetime.now(dt.UTC),
        sequence=sequence,
        is_snapshot=is_snapshot,
    )


def test_starts_uninitialized():
    mgr = OrderBookStateManager(EX, SYM)
    assert mgr.sync_state == OrderBookSyncState.UNINITIALIZED
    assert mgr.current() is None


def test_apply_snapshot_sets_synced_state():
    mgr = OrderBookStateManager(EX, SYM)
    mgr.apply_snapshot(_book([(100, 1)], [(101, 1)], sequence=1))
    assert mgr.sync_state == OrderBookSyncState.SYNCED
    current = mgr.current()
    assert current is not None
    assert current.bids[0].price == 100
    assert current.asks[0].price == 101


def test_update_before_snapshot_is_rejected():
    mgr = OrderBookStateManager(EX, SYM)
    applied = mgr.apply_update(_book([(100, 1)], [], sequence=2, is_snapshot=False))
    assert applied is False
    assert mgr.sync_state == OrderBookSyncState.UNINITIALIZED


def test_update_merges_levels_and_removes_on_zero_quantity():
    mgr = OrderBookStateManager(EX, SYM)
    t0 = dt.datetime.now(dt.UTC)
    mgr.apply_snapshot(_book([(100, 1), (99, 2)], [(101, 1)], sequence=1, ts=t0))
    applied = mgr.apply_update(
        _book(
            [(100, 0), (98, 5)], [], sequence=2, ts=t0 + dt.timedelta(seconds=1), is_snapshot=False
        )
    )
    assert applied is True
    current = mgr.current()
    prices = {lvl.price for lvl in current.bids}
    assert 100 not in prices  # removed by zero-quantity update
    assert 98 in prices
    assert 99 in prices


def test_duplicate_sequence_is_ignored():
    mgr = OrderBookStateManager(EX, SYM)
    t0 = dt.datetime.now(dt.UTC)
    mgr.apply_snapshot(_book([(100, 1)], [(101, 1)], sequence=5, ts=t0))
    applied = mgr.apply_update(_book([(100, 2)], [], sequence=5, ts=t0, is_snapshot=False))
    assert applied is False
    assert any(e.type == "duplicate_update_ignored" for e in mgr.events)


def test_sequence_gap_invalidates_state():
    mgr = OrderBookStateManager(EX, SYM)
    t0 = dt.datetime.now(dt.UTC)
    mgr.apply_snapshot(_book([(100, 1)], [(101, 1)], sequence=5, ts=t0))
    applied = mgr.apply_update(
        _book([(100, 2)], [], sequence=8, ts=t0 + dt.timedelta(seconds=1), is_snapshot=False)
    )
    assert applied is False
    assert mgr.sync_state == OrderBookSyncState.INVALID
    assert mgr.current() is None
    assert any(e.type == "invalidated" for e in mgr.events)


def test_stale_timestamp_update_rejected():
    mgr = OrderBookStateManager(EX, SYM)
    t0 = dt.datetime.now(dt.UTC)
    mgr.apply_snapshot(_book([(100, 1)], [(101, 1)], sequence=1, ts=t0))
    applied = mgr.apply_update(
        _book([(100, 2)], [], sequence=2, ts=t0 - dt.timedelta(seconds=5), is_snapshot=False)
    )
    assert applied is False
    assert any(e.type == "stale_update_rejected" for e in mgr.events)


def test_manager_becomes_stale_after_inactivity():
    mgr = OrderBookStateManager(EX, SYM, stale_after_seconds=0.01)
    mgr.apply_snapshot(
        _book(
            [(100, 1)],
            [(101, 1)],
            sequence=1,
            ts=dt.datetime.now(dt.UTC) - dt.timedelta(seconds=1),
        )
    )
    assert mgr.sync_state == OrderBookSyncState.STALE


def test_mismatched_symbol_raises():
    mgr = OrderBookStateManager(EX, SYM)
    other = OrderBook(
        exchange=EX,
        symbol="ETH-INR",
        bids=[],
        asks=[],
        timestamp=dt.datetime.now(dt.UTC),
        sequence=1,
        is_snapshot=True,
    )
    with pytest.raises(ValueError):
        mgr.apply_snapshot(other)


def test_crossed_book_is_flagged_not_rejected():
    mgr = OrderBookStateManager(EX, SYM)
    t0 = dt.datetime.now(dt.UTC)
    mgr.apply_snapshot(_book([(100, 1)], [(101, 1)], sequence=1, ts=t0))
    applied = mgr.apply_update(
        _book([(102, 1)], [], sequence=2, ts=t0 + dt.timedelta(seconds=1), is_snapshot=False)
    )
    assert applied is True
    assert any(e.type == "crossed_book_detected" for e in mgr.events)
