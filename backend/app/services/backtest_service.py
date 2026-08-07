"""Backtest orchestration — loads stored historical candles (task spec:
reuses `app/services/historical_downloader.py`'s data, never fetches
directly from CoinDCX mid-backtest) and runs them through
`app.backtesting.runner.BacktestRunner`, persisting configuration, results,
trade journal, and equity curve for later retrieval (task spec
§"Reproducibility": every backtest is independently re-derivable from its
stored config + dataset reference)."""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.backtesting.runner import BacktestConfig, BacktestResult, BacktestRunner
from app.core.logging import get_logger
from app.db import demo_repository as demo_repo
from app.db import repository as market_repo
from app.db.models import Backtest, User
from app.domain.market import CandleInterval
from app.domain.trading import new_id
from app.execution.demo_engine import RiskLimits
from app.execution.fees import FeeSchedule
from app.execution.slippage import SlippageModel

logger = get_logger(__name__)


class BacktestNotFoundError(Exception):
    pass


class BacktestService:
    def __init__(self) -> None:
        self._runner = BacktestRunner()

    async def run_backtest(
        self,
        session: AsyncSession,
        user: User,
        *,
        symbol: str,
        interval: CandleInterval,
        start: dt.datetime,
        end: dt.datetime,
        initial_capital: Decimal,
        exchange: str = "coindcx",
        base_currency: str = "USDT",
        name: str | None = None,
        fee_schedule: FeeSchedule | None = None,
        slippage_model: SlippageModel | None = None,
        limits: RiskLimits | None = None,
        synthetic_spread_pct: Decimal = Decimal("0.0005"),
    ) -> tuple[Backtest, BacktestResult]:
        if start >= end:
            raise ValueError("start must be before end")

        backtest_id = new_id()
        config = BacktestConfig(
            symbol=symbol,
            interval=interval,
            start=start,
            end=end,
            initial_capital=initial_capital,
            backtest_id=backtest_id,
            exchange=exchange,
            base_currency=base_currency,
            fee_schedule=fee_schedule,
            slippage_model=slippage_model,
            limits=limits,
            synthetic_spread_pct=synthetic_spread_pct,
        )

        row = await demo_repo.create_backtest(
            session,
            user_id=user.id,
            backtest_id=backtest_id,
            name=name,
            symbol=symbol,
            interval=interval.value,
            exchange=exchange,
            base_currency=base_currency,
            start_time=start,
            end_time=end,
            initial_capital=initial_capital,
            config={
                "synthetic_spread_pct": str(synthetic_spread_pct),
                "max_position_size_pct": str((limits or RiskLimits()).max_position_size_pct),
                "max_open_positions": (limits or RiskLimits()).max_open_positions,
            },
        )
        await session.flush()

        candles = await market_repo.get_candles(
            session, exchange=exchange, symbol=symbol, interval=interval.value, start=start, end=end
        )
        result = self._runner.run(config=config, candles=candles)
        await demo_repo.finalize_backtest(session, row, result)
        await session.commit()

        logger.info(
            "backtest_completed",
            backtest_id=backtest_id,
            symbol=symbol,
            status=result.status,
            num_trades=len(result.trades),
        )
        return row, result

    async def get_backtest(
        self, session: AsyncSession, user: User, backtest_id: uuid.UUID
    ) -> Backtest:
        row = await demo_repo.get_backtest(session, backtest_id)
        if row is None or row.user_id != user.id:
            raise BacktestNotFoundError(str(backtest_id))
        return row

    async def list_backtests(self, session: AsyncSession, user: User) -> list[Backtest]:
        return await demo_repo.list_backtests(session, user.id)

    async def get_backtest_detail(self, session: AsyncSession, user: User, backtest_id: uuid.UUID):
        row = await self.get_backtest(session, user, backtest_id)
        trades = await demo_repo.list_backtest_trades(session, row.id)
        equity_curve = await demo_repo.list_backtest_equity_curve(session, row.id)
        return row, trades, equity_curve
