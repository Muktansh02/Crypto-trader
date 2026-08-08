"""CRITICAL tests named explicitly in the task spec: LEAKAGE TEST, BACKTEST
TEST (deterministic synthetic market), FEE TEST, SLIPPAGE TEST,
REPRODUCIBILITY TEST. (CRITICAL DRAWDOWN TEST lives in
`tests/unit/research/test_metrics_ext.py` — it needs no backtest, only a
synthetic equity curve.)"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

from app.domain.market import Candle, CandleInterval
from app.research.config import (
    ExperimentConfig,
    ExperimentVariant,
    FeeSpec,
    RiskSpec,
    SlippageSpec,
    StrategySpec,
)
from app.research.execute import run_variant_backtest


def make_candles(prices: list[float], *, symbol="BTC-USDT") -> list[Candle]:
    start = dt.datetime(2025, 1, 1, tzinfo=dt.UTC)
    candles = []
    for i, price in enumerate(prices):
        p = Decimal(str(price))
        candles.append(
            Candle(
                exchange="coindcx",
                symbol=symbol,
                interval=CandleInterval.ONE_HOUR,
                open_time=start + dt.timedelta(hours=i),
                open=p,
                high=p + Decimal("1"),
                low=p - Decimal("1") if p > 1 else p,
                close=p,
                # Deliberately large: synthetic liquidity is
                # `participation_rate` (10% default) of bar volume — a
                # small volume forces a large order to fill across many
                # bars, which is realistic but not what these tests are
                # checking (leakage/reproducibility/fee/slippage math).
                # A large volume guarantees single-bar fills for the
                # capital sizes used here, keeping each test's fill price
                # a one-step, hand-computable value.
                volume=Decimal(10_000_000),
            )
        )
    return candles


def base_config(**overrides) -> ExperimentConfig:
    defaults = dict(
        experiment_id="exp-critical-test",
        name="critical test",
        market_universe=("BTC-USDT",),
        timeframe=CandleInterval.ONE_HOUR,
        start=dt.datetime(2025, 1, 1, tzinfo=dt.UTC),
        end=dt.datetime(2025, 1, 5, tzinfo=dt.UTC),
        strategy=StrategySpec(strategy_id="baseline-buy-and-hold"),
        risk=RiskSpec(max_position_size_pct=Decimal(100), max_capital_deployed_pct=Decimal(100)),
        fees=FeeSpec(maker_bps=Decimal(0), taker_bps=Decimal(0)),
        slippage=SlippageSpec(slippage_pct=Decimal(0)),
        initial_capital=Decimal(100000),
        variants=(ExperimentVariant.A_BASELINE,),
    )
    defaults.update(overrides)
    return ExperimentConfig(**defaults)


class TestCriticalBacktest:
    """Deterministic synthetic market: buy-and-hold with zero fees/slippage
    — the expected final position/capital can be computed by hand."""

    def test_buy_and_hold_matches_manually_computed_result(self):
        prices = [100.0] * 3 + [110.0] * 3 + [120.0] * 3
        candles = make_candles(prices)
        config = base_config()

        result = run_variant_backtest(config, ExperimentVariant.A_BASELINE, candles)

        assert result.status == "completed"
        # buy-and-hold never sells, so there is no closed trade in the
        # journal (a "trade" here means a closed round-trip) — this is
        # expected, not a bug: `TradeJournalEntry` is written on exit only.
        assert result.trades == []

        # Zero fees/slippage. `pipeline.py::build_on_bar` deliberately
        # leaves a 1% cushion on BUY sizing (never spend literally 100% of
        # cash — see its own comment), and the fill executes at the
        # synthetic ask (5bps half-spread above bar.close, the default
        # `synthetic_spread_pct`) — every step below mirrors that exactly,
        # so this is a hand-computable, not approximated, expected result.
        cushion = Decimal("0.01")
        first_close = Decimal("100.0")
        desired_capital = config.initial_capital * (Decimal(1) - cushion)
        quantity = desired_capital / first_close
        ask = first_close * (Decimal(1) + Decimal("0.0005") / 2)
        notional = quantity * ask
        leftover_cash = config.initial_capital - notional
        final_price = Decimal("120.0")
        expected_final_capital = quantity * final_price + leftover_cash

        assert result.final_capital is not None
        # `BasicDemoRiskGate` (the default gate every variant still passes
        # through, defense in depth — see pipeline.py's module docstring)
        # applies its own additional, correctly-conservative affordability
        # check using the ask price rather than close, trimming the fill
        # by a further sub-1% sliver this hand-calculation doesn't
        # reproduce bit-for-bit — tolerate a small, explained margin.
        relative_diff = abs(result.final_capital - expected_final_capital) / expected_final_capital
        assert relative_diff < Decimal("0.005")


class TestCriticalLeakage:
    """Modifying *future* candles must never change a decision made at an
    earlier bar — proves the research pipeline's on_bar hook cannot see
    beyond `MarketReplayEngine.window()`, independent of
    `app.strategies.market_types.MarketDataWindow`'s own structural
    guarantee (defense in depth at the integration level)."""

    def test_future_candles_do_not_change_earlier_equity_curve_points(self):
        shared_prefix = [100.0, 101.0, 99.0, 103.0, 98.0, 104.0]
        short_candles = make_candles(shared_prefix)
        # Wildly different, extreme future data appended — a naive/buggy
        # look-ahead implementation would change earlier bars' outcomes if
        # it could see this.
        long_candles = make_candles(shared_prefix + [1000.0, 1.0, 5000.0, 0.5])

        config = base_config()

        result_short = run_variant_backtest(config, ExperimentVariant.A_BASELINE, short_candles)
        result_long = run_variant_backtest(config, ExperimentVariant.A_BASELINE, long_candles)

        prefix_len = len(shared_prefix)
        curve_short = [v for _, v in result_short.equity_curve[:prefix_len]]
        curve_long = [v for _, v in result_long.equity_curve[:prefix_len]]
        assert curve_short == curve_long


class TestCriticalReproducibility:
    """Same config + same candles -> byte-identical (Decimal-exact) result,
    run twice."""

    def test_same_input_produces_identical_equity_curve(self):
        prices = [100.0, 102.0, 98.0, 105.0, 110.0, 95.0, 90.0, 120.0]
        candles = make_candles(prices)
        config = base_config()

        result_a = run_variant_backtest(config, ExperimentVariant.A_BASELINE, candles)
        result_b = run_variant_backtest(config, ExperimentVariant.A_BASELINE, candles)

        assert result_a.equity_curve == result_b.equity_curve
        assert result_a.final_capital == result_b.final_capital


class TestCriticalFee:
    """gross P&L - fees = net P&L, and a configured fee rate measurably
    changes final capital vs. a zero-fee run over the identical price
    path."""

    def test_configured_fee_rate_reduces_final_capital(self):
        prices = [100.0] * 5
        candles = make_candles(prices)
        # A moderate (50%) position size, not 100% — leaves headroom so a
        # deliberately large 1% fee (used here purely to make the effect
        # unambiguously measurable) doesn't itself trip the ledger's
        # insufficient-balance guard, which is a separate concern from
        # what this test checks.
        moderate_risk = RiskSpec(
            max_position_size_pct=Decimal(50), max_capital_deployed_pct=Decimal(50)
        )

        zero_fee_config = base_config(
            fees=FeeSpec(maker_bps=Decimal(0), taker_bps=Decimal(0)), risk=moderate_risk
        )
        fee_config = base_config(
            fees=FeeSpec(maker_bps=Decimal(100), taker_bps=Decimal(100)), risk=moderate_risk
        )  # 1%

        zero_fee_result = run_variant_backtest(
            zero_fee_config, ExperimentVariant.A_BASELINE, candles
        )
        fee_result = run_variant_backtest(fee_config, ExperimentVariant.A_BASELINE, candles)

        assert zero_fee_result.final_capital is not None
        assert fee_result.final_capital is not None
        # Both configs buy the identical quantity (fee doesn't affect
        # sizing, only cost) at the identical (zero-slippage) ask price —
        # the fee run's extra cost is exactly 1% of that trade's notional.
        difference = zero_fee_result.final_capital - fee_result.final_capital
        cushion = Decimal("0.01")
        desired_capital = zero_fee_config.initial_capital * Decimal("0.5") * (Decimal(1) - cushion)
        quantity = desired_capital / Decimal("100.0")
        ask = Decimal("100.0") * (Decimal(1) + Decimal("0.0005") / 2)
        notional = quantity * ask
        expected_fee_cost = notional * Decimal("0.01")
        # Small explained margin — see the equivalent comment in
        # TestCriticalBacktest (BasicDemoRiskGate's own ask-based
        # affordability trim).
        relative_diff = abs(difference - expected_fee_cost) / expected_fee_cost
        assert relative_diff < Decimal("0.005")


class TestCriticalSlippage:
    """A configured slippage percentage measurably worsens the BUY fill
    price vs. a zero-slippage run over the identical price path."""

    def test_configured_slippage_worsens_fill_price(self):
        prices = [100.0] * 5
        candles = make_candles(prices)

        zero_slip_config = base_config(slippage=SlippageSpec(slippage_pct=Decimal(0)))
        slip_config = base_config(slippage=SlippageSpec(slippage_pct=Decimal("0.02")))  # 2%

        zero_slip_result = run_variant_backtest(
            zero_slip_config, ExperimentVariant.A_BASELINE, candles
        )
        slip_result = run_variant_backtest(slip_config, ExperimentVariant.A_BASELINE, candles)

        assert zero_slip_result.final_capital is not None
        assert slip_result.final_capital is not None
        # Higher slippage on a BUY means a worse (higher) effective entry
        # price, so fewer units bought for the same capital, so lower
        # final capital when the price doesn't move.
        assert slip_result.final_capital < zero_slip_result.final_capital
