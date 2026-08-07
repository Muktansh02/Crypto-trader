"""Minimal object-mother helpers for building valid rows in tests.

Not a generic factory framework — just the small set of "give me a valid X"
helpers that integration tests actually need, each taking the session and
returning a persisted (flushed) ORM object with sensible defaults that can
be overridden via kwargs.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password
from app.db.models.enums import OrderSide, OrderType, StrategyStatus, TradingMode
from app.db.models.exchange import ExchangeAccount
from app.db.models.identity import User
from app.db.models.market import Coin, Market
from app.db.models.strategy import Strategy
from app.db.models.trading import Order


def unique_suffix() -> str:
    return uuid.uuid4().hex[:8]


async def make_user(session: AsyncSession, **overrides) -> User:
    suffix = unique_suffix()
    defaults = dict(
        email=f"user-{suffix}@example.com",
        password_hash=hash_password("correct-horse-battery-staple"),
        full_name="Test User",
    )
    defaults.update(overrides)
    user = User(**defaults)
    session.add(user)
    await session.flush()
    return user


async def make_exchange_account(session: AsyncSession, user: User, **overrides) -> ExchangeAccount:
    suffix = unique_suffix()
    defaults = dict(
        user_id=user.id,
        exchange_name="coindcx",
        display_name=f"main-{suffix}",
        default_mode=TradingMode.DEMO,
    )
    defaults.update(overrides)
    account = ExchangeAccount(**defaults)
    session.add(account)
    await session.flush()
    return account


async def make_coin(session: AsyncSession, **overrides) -> Coin:
    suffix = unique_suffix().upper()
    defaults = dict(symbol=f"C{suffix}", name=f"Coin {suffix}", decimals=8)
    defaults.update(overrides)
    coin = Coin(**defaults)
    session.add(coin)
    await session.flush()
    return coin


async def make_market(session: AsyncSession, **overrides) -> Market:
    base = overrides.pop("base_coin", None) or await make_coin(session)
    quote = overrides.pop("quote_coin", None) or await make_coin(session)
    suffix = unique_suffix().upper()
    defaults = dict(
        exchange_name="coindcx",
        symbol=f"{base.symbol}{quote.symbol}{suffix}",
        base_coin_id=base.id,
        quote_coin_id=quote.id,
        price_precision=2,
        quantity_precision=6,
        min_order_size=Decimal("0.0001"),
    )
    defaults.update(overrides)
    market = Market(**defaults)
    session.add(market)
    await session.flush()
    return market


async def make_strategy(session: AsyncSession, owner: User, **overrides) -> Strategy:
    suffix = unique_suffix()
    defaults = dict(
        owner_id=owner.id,
        name=f"strategy-{suffix}",
        strategy_type="trend_following",
        status=StrategyStatus.DRAFT,
    )
    defaults.update(overrides)
    strategy = Strategy(**defaults)
    session.add(strategy)
    await session.flush()
    return strategy


async def make_order(
    session: AsyncSession, exchange_account: ExchangeAccount, market: Market, **overrides
) -> Order:
    suffix = unique_suffix()
    defaults = dict(
        exchange_account_id=exchange_account.id,
        market_id=market.id,
        mode=TradingMode.DEMO,
        side=OrderSide.BUY,
        order_type=OrderType.MARKET,
        quantity=Decimal("1.5"),
        client_order_id=f"cid-{suffix}",
        submitted_at=datetime.now(UTC),
    )
    defaults.update(overrides)
    order = Order(**defaults)
    session.add(order)
    await session.flush()
    return order
