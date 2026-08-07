from __future__ import annotations

from decimal import Decimal

from app.execution.fees import FeeModel, FeeRate, FeeSchedule


def test_default_fee_rate_applied():
    model = FeeModel()
    fee = model.compute_fee(
        exchange="coindcx", symbol="BTC-INR", notional=Decimal(10_000), is_maker=False
    )
    assert fee == Decimal(10_000) * Decimal(10) / Decimal(10_000)  # 10 bps default


def test_maker_taker_rates_differ():
    schedule = FeeSchedule(default=FeeRate(maker_bps=Decimal(5), taker_bps=Decimal(20)))
    model = FeeModel(schedule)
    maker_fee = model.compute_fee(
        exchange="coindcx", symbol="BTC-INR", notional=Decimal(1000), is_maker=True
    )
    taker_fee = model.compute_fee(
        exchange="coindcx", symbol="BTC-INR", notional=Decimal(1000), is_maker=False
    )
    assert maker_fee < taker_fee
    assert maker_fee == Decimal(1000) * Decimal(5) / Decimal(10_000)
    assert taker_fee == Decimal(1000) * Decimal(20) / Decimal(10_000)


def test_resolution_priority_strategy_over_account_over_market_over_exchange_over_default():
    schedule = FeeSchedule(
        default=FeeRate(maker_bps=Decimal(1), taker_bps=Decimal(1)),
        per_exchange={"coindcx": FeeRate(maker_bps=Decimal(2), taker_bps=Decimal(2))},
        per_market={"coindcx:BTC-INR": FeeRate(maker_bps=Decimal(3), taker_bps=Decimal(3))},
        per_account={"acct-1": FeeRate(maker_bps=Decimal(4), taker_bps=Decimal(4))},
        per_strategy={"strat-1": FeeRate(maker_bps=Decimal(5), taker_bps=Decimal(5))},
    )
    model = FeeModel(schedule)

    assert model.compute_fee(
        exchange="coindcx", symbol="ETH-INR", notional=Decimal(1000), is_maker=True
    ) == Decimal(
        "0.2"
    )  # exchange-level (2 bps)
    assert model.compute_fee(
        exchange="coindcx", symbol="BTC-INR", notional=Decimal(1000), is_maker=True
    ) == Decimal(
        "0.3"
    )  # market-level (3 bps)
    assert model.compute_fee(
        exchange="coindcx",
        symbol="BTC-INR",
        notional=Decimal(1000),
        is_maker=True,
        account_id="acct-1",
    ) == Decimal(
        "0.4"
    )  # account-level (4 bps)
    assert model.compute_fee(
        exchange="coindcx",
        symbol="BTC-INR",
        notional=Decimal(1000),
        is_maker=True,
        account_id="acct-1",
        strategy_id="strat-1",
    ) == Decimal(
        "0.5"
    )  # strategy-level (5 bps) wins over everything


def test_negative_notional_rejected():
    model = FeeModel()
    import pytest

    with pytest.raises(ValueError):
        model.compute_fee(
            exchange="coindcx", symbol="BTC-INR", notional=Decimal(-1), is_maker=False
        )
