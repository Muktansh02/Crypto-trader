"""Repository CRUD tests against a real PostgreSQL database."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import CredentialCipher, hash_password, verify_password
from app.db.models.enums import (
    NotificationChannel,
    TradingMode,
    WalletType,
)
from app.repositories.exchange import ApiCredentialRepository, ExchangeAccountRepository
from app.repositories.identity import RoleRepository, UserRepository, UserRoleRepository
from app.repositories.market import CoinRepository, MarketRepository
from app.repositories.market_data import CandleRepository
from app.repositories.notification import NotificationRepository
from app.repositories.risk import RiskProfileRepository, RiskRuleRepository
from app.repositories.strategy import StrategyParameterRepository, StrategyRepository
from app.repositories.trading import OrderRepository, TradeRepository
from app.repositories.wallet import WalletRepository
from app.repositories.watchlist import (
    FavoriteRepository,
    WatchlistItemRepository,
    WatchlistRepository,
)
from tests.fixtures.factories import (
    make_coin,
    make_exchange_account,
    make_market,
    make_order,
    make_strategy,
    make_user,
)

pytestmark = pytest.mark.integration


class TestUserRepository:
    async def test_create_and_get(self, db_session: AsyncSession) -> None:
        repo = UserRepository(db_session)
        user = await repo.create(email="crud@example.com", password_hash=hash_password("s3cret123"))
        fetched = await repo.get(user.id)
        assert fetched is not None
        assert fetched.email == "crud@example.com"

    async def test_get_by_email(self, db_session: AsyncSession) -> None:
        repo = UserRepository(db_session)
        await repo.create(email="findme@example.com", password_hash=hash_password("s3cret123"))
        found = await repo.get_by_email("findme@example.com")
        assert found is not None
        assert found.email == "findme@example.com"

    async def test_get_by_email_missing_returns_none(self, db_session: AsyncSession) -> None:
        repo = UserRepository(db_session)
        assert await repo.get_by_email("nobody@example.com") is None

    async def test_update(self, db_session: AsyncSession) -> None:
        repo = UserRepository(db_session)
        user = await repo.create(
            email="update@example.com", password_hash=hash_password("s3cret123")
        )
        updated = await repo.update(user, full_name="New Name")
        assert updated.full_name == "New Name"

    async def test_delete(self, db_session: AsyncSession) -> None:
        repo = UserRepository(db_session)
        user = await repo.create(
            email="delete@example.com", password_hash=hash_password("s3cret123")
        )
        await repo.delete(user)
        assert await repo.get(user.id) is None

    async def test_password_hash_roundtrip(self, db_session: AsyncSession) -> None:
        repo = UserRepository(db_session)
        user = await repo.create(
            email="pw@example.com", password_hash=hash_password("correct-horse")
        )
        assert verify_password("correct-horse", user.password_hash)
        assert not verify_password("wrong-password", user.password_hash)


class TestRoleAssignment:
    async def test_seeded_roles_are_queryable(self, db_session: AsyncSession) -> None:
        repo = RoleRepository(db_session)
        admin = await repo.get_by_name("admin")
        assert admin is not None

    async def test_assign_and_revoke_role(self, db_session: AsyncSession) -> None:
        user = await make_user(db_session)
        role_repo = RoleRepository(db_session)
        role = await role_repo.get_by_name("trader")
        assert role is not None

        user_role_repo = UserRoleRepository(db_session)
        await user_role_repo.assign(user.id, role.id)
        assigned = await user_role_repo.list_for_user(user.id)
        assert len(assigned) == 1

        revoked = await user_role_repo.revoke(user.id, role.id)
        assert revoked is True
        assert await user_role_repo.list_for_user(user.id) == []


class TestExchangeAccountAndCredentials:
    async def test_create_account_and_encrypted_credential(self, db_session: AsyncSession) -> None:
        user = await make_user(db_session)
        account_repo = ExchangeAccountRepository(db_session)
        account = await account_repo.create(
            user_id=user.id, exchange_name="coindcx", display_name="primary"
        )

        cipher = CredentialCipher(key="PGKxvGCqI-nulOFvgQpDLtRDBLZ2t5oxRr_zTHPCP4o=")
        cred_repo = ApiCredentialRepository(db_session)
        credential = await cred_repo.create(
            exchange_account_id=account.id,
            exchange_name="coindcx",
            api_key_encrypted=cipher.encrypt("plaintext-api-key"),
            api_secret_encrypted=cipher.encrypt("plaintext-api-secret"),
        )

        assert credential.api_key_encrypted != "plaintext-api-key"
        assert cipher.decrypt(credential.api_key_encrypted) == "plaintext-api-key"

        fetched = await cred_repo.get_by_exchange_account(account.id)
        assert fetched is not None
        assert fetched.id == credential.id

    async def test_list_for_user(self, db_session: AsyncSession) -> None:
        user = await make_user(db_session)
        repo = ExchangeAccountRepository(db_session)
        await repo.create(user_id=user.id, exchange_name="coindcx", display_name="a")
        await repo.create(user_id=user.id, exchange_name="coindcx", display_name="b")
        accounts = await repo.list_for_user(user.id)
        assert len(accounts) == 2


class TestWalletRepository:
    async def test_get_by_account_type_currency(self, db_session: AsyncSession) -> None:
        user = await make_user(db_session)
        account = await make_exchange_account(db_session, user)
        repo = WalletRepository(db_session)
        await repo.create(
            exchange_account_id=account.id,
            wallet_type=WalletType.DEMO,
            currency="USDT",
            available_balance=Decimal(1000),
        )
        wallet = await repo.get_by_account_type_currency(account.id, WalletType.DEMO, "USDT")
        assert wallet is not None
        assert wallet.available_balance == Decimal(1000)


class TestMarketAndCandles:
    async def test_market_lookup_by_exchange_symbol(self, db_session: AsyncSession) -> None:
        market = await make_market(db_session)
        repo = MarketRepository(db_session)
        found = await repo.get_by_exchange_symbol(market.exchange_name, market.symbol)
        assert found is not None
        assert found.id == market.id

    async def test_candle_upsert_inserts_then_updates(self, db_session: AsyncSession) -> None:
        market = await make_market(db_session)
        repo = CandleRepository(db_session)
        now = datetime.now(UTC).replace(microsecond=0)

        await repo.upsert(
            market_id=market.id,
            interval="1h",
            time=now,
            open=Decimal(100),
            high=Decimal(110),
            low=Decimal(95),
            close=Decimal(105),
            volume=Decimal(10),
        )
        candle = await repo.upsert(
            market_id=market.id,
            interval="1h",
            time=now,
            open=Decimal(100),
            high=Decimal(120),  # price moved up within the same still-forming candle
            low=Decimal(95),
            close=Decimal(118),
            volume=Decimal(25),
        )
        assert candle.high == Decimal(120)
        assert candle.volume == Decimal(25)

        results = await repo.list_range(market.id, "1h", now, now)
        assert len(results) == 1


class TestOrdersAndTrades:
    async def test_order_lookup_by_client_order_id(self, db_session: AsyncSession) -> None:
        user = await make_user(db_session)
        account = await make_exchange_account(db_session, user)
        market = await make_market(db_session)
        order = await make_order(db_session, account, market, client_order_id="unique-cid-1")

        repo = OrderRepository(db_session)
        found = await repo.get_by_client_order_id("unique-cid-1")
        assert found is not None
        assert found.id == order.id

    async def test_list_open_orders_for_account(self, db_session: AsyncSession) -> None:
        user = await make_user(db_session)
        account = await make_exchange_account(db_session, user)
        market = await make_market(db_session)
        await make_order(db_session, account, market)

        repo = OrderRepository(db_session)
        open_orders = await repo.list_open_for_account(account.id)
        assert len(open_orders) == 1

    async def test_trade_fill_against_order(self, db_session: AsyncSession) -> None:
        user = await make_user(db_session)
        account = await make_exchange_account(db_session, user)
        market = await make_market(db_session)
        order = await make_order(db_session, account, market)

        trade_repo = TradeRepository(db_session)
        await trade_repo.create(
            order_id=order.id,
            quantity=Decimal("1.5"),
            price=Decimal(50000),
            executed_at=datetime.now(UTC),
        )
        trades = await trade_repo.list_for_order(order.id)
        assert len(trades) == 1
        assert trades[0].price == Decimal(50000)


class TestStrategyAndParameters:
    async def test_active_parameters_filtering(self, db_session: AsyncSession) -> None:
        user = await make_user(db_session)
        strategy = await make_strategy(db_session, user)
        param_repo = StrategyParameterRepository(db_session)
        await param_repo.create(
            strategy_id=strategy.id,
            version=1,
            param_key="rsi_period",
            param_value={"value": 14},
            param_type="int",
            is_active=True,
        )
        await param_repo.create(
            strategy_id=strategy.id,
            version=0,
            param_key="rsi_period",
            param_value={"value": 21},
            param_type="int",
            is_active=False,
        )
        active = await param_repo.get_active_params(strategy.id)
        assert len(active) == 1
        assert active[0].param_value == {"value": 14}

    async def test_list_for_owner(self, db_session: AsyncSession) -> None:
        user = await make_user(db_session)
        await make_strategy(db_session, user)
        repo = StrategyRepository(db_session)
        strategies = await repo.list_for_owner(user.id)
        assert len(strategies) == 1


class TestRiskProfileAndRules:
    async def test_enabled_rules_ordered_by_priority(self, db_session: AsyncSession) -> None:
        user = await make_user(db_session)
        strategy = await make_strategy(db_session, user)
        profile_repo = RiskProfileRepository(db_session)
        profile = await profile_repo.create(
            strategy_id=strategy.id,
            mode=TradingMode.DEMO,
            max_position_pct=Decimal(10),
            max_asset_exposure_pct=Decimal(20),
            max_strategy_exposure_pct=Decimal(30),
            max_portfolio_exposure_pct=Decimal(50),
            max_daily_loss_pct=Decimal(5),
            max_drawdown_pct=Decimal(15),
        )
        rule_repo = RiskRuleRepository(db_session)
        await rule_repo.create(
            risk_profile_id=profile.id, rule_type="kill_switch", action="veto", priority=1
        )
        await rule_repo.create(
            risk_profile_id=profile.id, rule_type="max_daily_loss", action="downsize", priority=50
        )
        await rule_repo.create(
            risk_profile_id=profile.id,
            rule_type="disabled_rule",
            action="alert",
            priority=0,
            is_enabled=False,
        )

        enabled = await rule_repo.list_enabled_for_profile(profile.id)
        assert [r.rule_type for r in enabled] == ["kill_switch", "max_daily_loss"]

    async def test_get_by_strategy_mode(self, db_session: AsyncSession) -> None:
        user = await make_user(db_session)
        strategy = await make_strategy(db_session, user)
        profile_repo = RiskProfileRepository(db_session)
        await profile_repo.create(
            strategy_id=strategy.id,
            mode=TradingMode.LIVE,
            max_position_pct=Decimal(5),
            max_asset_exposure_pct=Decimal(10),
            max_strategy_exposure_pct=Decimal(15),
            max_portfolio_exposure_pct=Decimal(25),
            max_daily_loss_pct=Decimal(2),
            max_drawdown_pct=Decimal(8),
        )
        found = await profile_repo.get_by_strategy_mode(strategy.id, TradingMode.LIVE)
        assert found is not None
        missing = await profile_repo.get_by_strategy_mode(strategy.id, TradingMode.DEMO)
        assert missing is None


class TestNotificationRepository:
    async def test_list_pending(self, db_session: AsyncSession) -> None:
        user = await make_user(db_session)
        repo = NotificationRepository(db_session)
        await repo.create(
            user_id=user.id, channel=NotificationChannel.EMAIL, event_type="order_filled"
        )
        pending = await repo.list_pending()
        assert len(pending) == 1


class TestWatchlistAndFavorites:
    async def test_watchlist_items_ordering(self, db_session: AsyncSession) -> None:
        user = await make_user(db_session)
        market_a = await make_market(db_session)
        market_b = await make_market(db_session)

        watchlist_repo = WatchlistRepository(db_session)
        watchlist = await watchlist_repo.create(user_id=user.id, name="majors")

        item_repo = WatchlistItemRepository(db_session)
        await item_repo.create(watchlist_id=watchlist.id, market_id=market_b.id, sort_order=1)
        await item_repo.create(watchlist_id=watchlist.id, market_id=market_a.id, sort_order=0)

        items = await item_repo.list_for_watchlist(watchlist.id)
        assert [i.market_id for i in items] == [market_a.id, market_b.id]

    async def test_favorite_repository(self, db_session: AsyncSession) -> None:
        user = await make_user(db_session)
        market = await make_market(db_session)
        repo = FavoriteRepository(db_session)
        await repo.create(user_id=user.id, market_id=market.id)
        favorites = await repo.list_for_user(user.id)
        assert len(favorites) == 1


class TestCoinRepository:
    async def test_get_by_symbol_uppercases(self, db_session: AsyncSession) -> None:
        coin = await make_coin(db_session, symbol="ZZZ")
        repo = CoinRepository(db_session)
        found = await repo.get_by_symbol("zzz")
        assert found is not None
        assert found.id == coin.id
