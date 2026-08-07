"""Foreign key, cascade, unique, and CHECK constraint behavior.

These assert the database *enforces* the rules DATABASE.md documents —
not just that the ORM happens to behave, since application-layer bugs must
not be able to violate them (SECURITY.md §4: DB-level enforcement, not just
app-level).
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.enums import OrderSide, OrderType, TradingMode, WalletType
from app.db.models.identity import DashboardPreference
from app.db.models.strategy import Strategy
from app.db.models.trading import Order, Trade
from app.db.models.wallet import Wallet
from tests.fixtures.factories import (
    make_exchange_account,
    make_market,
    make_order,
    make_user,
)

pytestmark = pytest.mark.integration


class TestCascadeDeletes:
    async def test_deleting_user_cascades_dashboard_preference(
        self, db_session: AsyncSession
    ) -> None:
        user = await make_user(db_session)
        db_session.add(DashboardPreference(user_id=user.id))
        await db_session.flush()

        await db_session.delete(user)
        await db_session.flush()

        result = await db_session.execute(
            select(DashboardPreference).where(DashboardPreference.user_id == user.id)
        )
        assert result.scalar_one_or_none() is None

    async def test_deleting_exchange_account_cascades_wallets(
        self, db_session: AsyncSession
    ) -> None:
        user = await make_user(db_session)
        account = await make_exchange_account(db_session, user)
        db_session.add(
            Wallet(exchange_account_id=account.id, wallet_type=WalletType.DEMO, currency="USDT")
        )
        await db_session.flush()

        await db_session.delete(account)
        await db_session.flush()

        result = await db_session.execute(
            select(Wallet).where(Wallet.exchange_account_id == account.id)
        )
        assert result.scalar_one_or_none() is None

    async def test_deleting_order_cascades_trades(self, db_session: AsyncSession) -> None:
        user = await make_user(db_session)
        account = await make_exchange_account(db_session, user)
        market = await make_market(db_session)
        order = await make_order(db_session, account, market)
        db_session.add(
            Trade(
                order_id=order.id,
                quantity=Decimal(1),
                price=Decimal(100),
                executed_at=datetime.now(UTC),
            )
        )
        await db_session.flush()

        await db_session.delete(order)
        await db_session.flush()

        result = await db_session.execute(select(Trade).where(Trade.order_id == order.id))
        assert result.scalar_one_or_none() is None


class TestRestrictedDeletes:
    async def test_cannot_delete_user_with_exchange_account(self, db_session: AsyncSession) -> None:
        """`exchange_accounts.user_id` has no ON DELETE CASCADE — a user with
        financial accounts must be deactivated, not hard-deleted."""
        user = await make_user(db_session)
        await make_exchange_account(db_session, user)

        await db_session.delete(user)
        with pytest.raises(IntegrityError):
            await db_session.flush()


class TestUniqueConstraints:
    async def test_duplicate_user_email_rejected(self, db_session: AsyncSession) -> None:
        # `make_*` factory helpers flush immediately, so the constraint
        # violation surfaces on the second call itself, not a later flush.
        await make_user(db_session, email="dupe@example.com")
        with pytest.raises(IntegrityError):
            await make_user(db_session, email="dupe@example.com")

    async def test_duplicate_client_order_id_rejected(self, db_session: AsyncSession) -> None:
        user = await make_user(db_session)
        account = await make_exchange_account(db_session, user)
        market = await make_market(db_session)
        await make_order(db_session, account, market, client_order_id="dupe-cid")
        with pytest.raises(IntegrityError):
            await make_order(db_session, account, market, client_order_id="dupe-cid")

    async def test_duplicate_wallet_type_currency_rejected(self, db_session: AsyncSession) -> None:
        user = await make_user(db_session)
        account = await make_exchange_account(db_session, user)
        db_session.add(
            Wallet(exchange_account_id=account.id, wallet_type=WalletType.DEMO, currency="USDT")
        )
        db_session.add(
            Wallet(exchange_account_id=account.id, wallet_type=WalletType.DEMO, currency="USDT")
        )
        with pytest.raises(IntegrityError):
            await db_session.flush()


class TestCheckConstraints:
    async def test_order_quantity_must_be_positive(self, db_session: AsyncSession) -> None:
        user = await make_user(db_session)
        account = await make_exchange_account(db_session, user)
        market = await make_market(db_session)
        db_session.add(
            Order(
                exchange_account_id=account.id,
                market_id=market.id,
                mode=TradingMode.DEMO,
                side=OrderSide.BUY,
                order_type=OrderType.MARKET,
                quantity=Decimal(-1),
                client_order_id="neg-qty",
            )
        )
        with pytest.raises(IntegrityError):
            await db_session.flush()

    async def test_wallet_balance_cannot_go_negative(self, db_session: AsyncSession) -> None:
        user = await make_user(db_session)
        account = await make_exchange_account(db_session, user)
        db_session.add(
            Wallet(
                exchange_account_id=account.id,
                wallet_type=WalletType.LIVE,
                currency="USDT",
                available_balance=Decimal(-5),
            )
        )
        with pytest.raises(IntegrityError):
            await db_session.flush()

    async def test_strategy_advisory_weight_must_be_within_unit_interval(
        self, db_session: AsyncSession
    ) -> None:
        user = await make_user(db_session)
        db_session.add(
            Strategy(
                owner_id=user.id,
                name="bad-weight",
                strategy_type="trend_following",
                advisory_weight=Decimal("1.5"),
            )
        )
        with pytest.raises(IntegrityError):
            await db_session.flush()

    async def test_email_format_check(self, db_session: AsyncSession) -> None:
        from app.db.models.identity import User

        db_session.add(User(email="not-an-email", password_hash="x"))
        with pytest.raises(IntegrityError):
            await db_session.flush()


class TestEnumColumnsRejectInvalidValues:
    async def test_invalid_trading_mode_rejected(self, db_session: AsyncSession) -> None:
        user = await make_user(db_session)
        account = await make_exchange_account(db_session, user)
        with pytest.raises(Exception):  # noqa: B017 - asyncpg raises its own InvalidTextRepresentationError
            await db_session.execute(
                text(
                    "INSERT INTO wallets (exchange_account_id, wallet_type, currency) "
                    "VALUES (:acct, 'not_a_mode', 'USDT')"
                ),
                {"acct": account.id},
            )
