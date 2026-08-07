"""Pydantic domain schema validation — no database required (TESTING.md §2,
"Unit Tests": domain-layer rules must be testable with plain Python objects).
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.db.models.enums import AIAnalysisStance, OrderSide, OrderType, TestRunType, TradingMode
from app.domain.schemas.analytics import PerformanceMetricCreate, TestRunCreate
from app.domain.schemas.identity import UserCreate
from app.domain.schemas.market_data import CandleCreate
from app.domain.schemas.risk import RiskRuleCreate
from app.domain.schemas.trading import OrderCreate

pytestmark = pytest.mark.unit


class TestUserCreate:
    def test_normalizes_email_to_lowercase(self) -> None:
        user = UserCreate(email="Trader@Example.COM", password="hunter22222")
        assert user.email == "trader@example.com"

    def test_rejects_short_password(self) -> None:
        with pytest.raises(ValidationError):
            UserCreate(email="a@b.com", password="short")

    def test_rejects_invalid_email(self) -> None:
        with pytest.raises(ValidationError):
            UserCreate(email="not-an-email", password="hunter22222")


class TestOrderCreate:
    def _base_kwargs(self, **overrides) -> dict:
        kwargs = dict(
            market_id="00000000-0000-0000-0000-000000000001",
            mode=TradingMode.DEMO,
            side=OrderSide.BUY,
            order_type=OrderType.MARKET,
            quantity=Decimal(1),
            client_order_id="cid-1",
        )
        kwargs.update(overrides)
        return kwargs

    def test_market_order_needs_no_price(self) -> None:
        order = OrderCreate(**self._base_kwargs())
        assert order.price is None

    def test_limit_order_requires_price(self) -> None:
        with pytest.raises(ValidationError, match="require a price"):
            OrderCreate(**self._base_kwargs(order_type=OrderType.LIMIT))

    def test_limit_order_with_price_is_valid(self) -> None:
        order = OrderCreate(**self._base_kwargs(order_type=OrderType.LIMIT, price=Decimal(100)))
        assert order.price == Decimal(100)

    def test_stop_loss_requires_stop_price(self) -> None:
        with pytest.raises(ValidationError, match="require a stop_price"):
            OrderCreate(**self._base_kwargs(order_type=OrderType.STOP_LOSS))

    def test_rejects_zero_quantity(self) -> None:
        with pytest.raises(ValidationError):
            OrderCreate(**self._base_kwargs(quantity=Decimal(0)))

    def test_rejects_negative_quantity(self) -> None:
        with pytest.raises(ValidationError):
            OrderCreate(**self._base_kwargs(quantity=Decimal(-5)))


class TestCandleCreate:
    def _base_kwargs(self, **overrides) -> dict:
        kwargs = dict(
            market_id="00000000-0000-0000-0000-000000000001",
            interval="1h",
            time=datetime.now(UTC),
            open=Decimal(100),
            high=Decimal(110),
            low=Decimal(95),
            close=Decimal(105),
            volume=Decimal(10),
        )
        kwargs.update(overrides)
        return kwargs

    def test_valid_ohlc_accepted(self) -> None:
        candle = CandleCreate(**self._base_kwargs())
        assert candle.high == Decimal(110)

    def test_rejects_high_below_open(self) -> None:
        with pytest.raises(ValidationError, match="OHLC"):
            CandleCreate(**self._base_kwargs(high=Decimal(90)))

    def test_rejects_invalid_interval(self) -> None:
        with pytest.raises(ValidationError, match="interval"):
            CandleCreate(**self._base_kwargs(interval="3m"))

    def test_rejects_negative_volume(self) -> None:
        with pytest.raises(ValidationError):
            CandleCreate(**self._base_kwargs(volume=Decimal(-1)))


class TestRiskRuleCreate:
    def test_rejects_unknown_action(self) -> None:
        with pytest.raises(ValidationError, match="action must be one of"):
            RiskRuleCreate(rule_type="max_daily_loss", action="explode")

    def test_accepts_known_action(self) -> None:
        rule = RiskRuleCreate(rule_type="max_daily_loss", action="veto")
        assert rule.action == "veto"

    def test_rejects_unknown_comparison_operator(self) -> None:
        with pytest.raises(ValidationError, match="comparison_operator"):
            RiskRuleCreate(rule_type="max_daily_loss", action="veto", comparison_operator="!=")


class TestTestRunCreate:
    def test_backtest_requires_data_window(self) -> None:
        with pytest.raises(ValidationError, match="backtest runs require"):
            TestRunCreate(
                strategy_id="00000000-0000-0000-0000-000000000001", run_type=TestRunType.BACKTEST
            )

    def test_forward_test_does_not_require_data_window(self) -> None:
        run = TestRunCreate(
            strategy_id="00000000-0000-0000-0000-000000000001", run_type=TestRunType.FORWARD_TEST
        )
        assert run.data_start_at is None


class TestPerformanceMetricCreate:
    def _base_kwargs(self, **overrides) -> dict:
        start = datetime(2026, 1, 1, tzinfo=UTC)
        end = datetime(2026, 1, 2, tzinfo=UTC)
        kwargs = dict(period="daily", period_start=start, period_end=end)
        kwargs.update(overrides)
        return kwargs

    def test_requires_exactly_one_subject(self) -> None:
        with pytest.raises(ValidationError, match="exactly one"):
            PerformanceMetricCreate(**self._base_kwargs())

    def test_rejects_both_subjects_set(self) -> None:
        with pytest.raises(ValidationError, match="exactly one"):
            PerformanceMetricCreate(
                **self._base_kwargs(
                    trading_session_id="00000000-0000-0000-0000-000000000001",
                    test_run_id="00000000-0000-0000-0000-000000000002",
                )
            )

    def test_accepts_single_subject(self) -> None:
        metric = PerformanceMetricCreate(
            **self._base_kwargs(trading_session_id="00000000-0000-0000-0000-000000000001")
        )
        assert metric.trading_session_id is not None

    def test_rejects_period_end_before_start(self) -> None:
        start = datetime(2026, 1, 2, tzinfo=UTC)
        end = datetime(2026, 1, 1, tzinfo=UTC)
        with pytest.raises(ValidationError, match="period_end"):
            PerformanceMetricCreate(
                period="daily",
                period_start=start,
                period_end=end,
                trading_session_id="00000000-0000-0000-0000-000000000001",
            )


def test_ai_analysis_stance_enum_values() -> None:
    assert {s.value for s in AIAnalysisStance} == {"bullish", "bearish", "neutral"}
