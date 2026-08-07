"""Market Replay session orchestration (task spec §"Market Replay",
§"Replay Speed", §"Demo Controls": "Run historical replay / Pause /
Resume / Change replay speed").

A replay session is always bound to an existing Demo Account — fills
generated while stepping through history are applied to that account's real
ledger/positions/orders via the exact same persistence path a live manual
order uses (`app/services/demo_account_service.py`), so a replayed trade and
a live demo trade are indistinguishable in the account's trade journal
except for their `execution_details.liquidity_source` (book vs. synthetic
candle volume) and timestamps.

This REST API is request/response, not a persistent WebSocket connection —
"speed" therefore governs how many bars one `advance()` call processes and
is stored for the frontend's UI/pacing reference, rather than driving a
server-side sleep loop between HTTP requests (that would require a
long-lived connection this phase's transport doesn't have). A future
WebSocket gateway (already noted as outstanding in `TASKS.md`) could reuse
`MarketReplayEngine.run_paced` directly for a true "watch it play" stream.
"""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.backtesting.replay import MarketReplayEngine, ReplayState
from app.core.logging import get_logger
from app.db import demo_repository as demo_repo
from app.db import repository as market_repo
from app.db.models import DemoAccount, MarketReplaySession, User
from app.domain.market import CandleInterval
from app.services.demo_account_service import DemoAccountNotFoundError, DemoAccountService

logger = get_logger(__name__)

_BARS_PER_SPEED = {
    "paused": 0,
    "1x": 1,
    "2x": 2,
    "5x": 5,
    "10x": 10,
    "50x": 50,
    "100x": 100,
    "max": 500,
}


class ReplaySessionNotFoundError(Exception):
    pass


class ReplayService:
    def __init__(self, account_service: DemoAccountService):
        self.account_service = account_service

    async def create_session(
        self,
        session: AsyncSession,
        user: User,
        *,
        demo_account_id: uuid.UUID,
        symbol: str,
        interval: CandleInterval,
        start,
        end,
        exchange: str = "coindcx",
    ) -> MarketReplaySession:
        account = await demo_repo.get_demo_account(session, demo_account_id)
        if account is None or account.user_id != user.id:
            raise DemoAccountNotFoundError(str(demo_account_id))

        row = await demo_repo.create_replay_session(
            session,
            user_id=user.id,
            demo_account_id=account.id,
            symbol=symbol,
            interval=interval.value,
            exchange=exchange,
            start_time=start,
            end_time=end,
            initial_capital=account.initial_capital,
        )
        await session.commit()
        logger.info("replay_session_created", replay_id=str(row.id), account_id=str(account.id))
        return row

    async def get_session(
        self, session: AsyncSession, user: User, replay_id: uuid.UUID
    ) -> MarketReplaySession:
        row = await demo_repo.get_replay_session(session, replay_id)
        if row is None or row.user_id != user.id:
            raise ReplaySessionNotFoundError(str(replay_id))
        return row

    async def list_sessions(self, session: AsyncSession, user: User) -> list[MarketReplaySession]:
        return await demo_repo.list_replay_sessions(session, user.id)

    async def set_speed(
        self, session: AsyncSession, user: User, replay_id: uuid.UUID, speed: str
    ) -> MarketReplaySession:
        row = await self.get_session(session, user, replay_id)
        row.speed = speed
        row.status = "paused" if speed == "paused" else row.status
        await session.commit()
        return row

    async def pause(
        self, session: AsyncSession, user: User, replay_id: uuid.UUID
    ) -> MarketReplaySession:
        row = await self.get_session(session, user, replay_id)
        row.status = "paused"
        await session.commit()
        return row

    async def advance(
        self, session: AsyncSession, user: User, replay_id: uuid.UUID, *, bars: int | None = None
    ) -> dict:
        row = await self.get_session(session, user, replay_id)
        if row.demo_account_id is None:
            raise ValueError("replay session has no linked demo account")
        account: DemoAccount | None = await demo_repo.get_demo_account(session, row.demo_account_id)
        if account is None:
            raise DemoAccountNotFoundError(str(row.demo_account_id))

        candles = await market_repo.get_candles(
            session,
            exchange=row.exchange,
            symbol=row.symbol,
            interval=row.interval,
            start=row.start_time,
            end=row.end_time,
        )
        if not candles:
            row.status = "completed"
            await session.commit()
            return {
                "status": "completed",
                "reason": "no_data",
                "cursor_index": 0,
                "progress_pct": "100",
            }

        demo_engine = self.account_service.build_engine_for(account)
        replay_engine = MarketReplayEngine(
            symbol=row.symbol,
            interval=CandleInterval(row.interval),
            candles=candles,
            engine=demo_engine,
            limits=self.account_service.risk_limits_for(account),
            exchange=row.exchange,
        )
        replay_engine.cursor_index = min(row.cursor_index, len(candles))

        ledger = await demo_repo.load_ledger(session, account)
        position_row = await demo_repo.get_or_create_position(session, account.id, row.symbol)
        position = demo_repo.row_to_position(position_row)
        open_orders = {
            o.order_id: o
            for o in await demo_repo.load_open_orders(session, account.id)
            if o.symbol == row.symbol
        }
        orders_before = list(open_orders.values())

        state = ReplayState(
            account_id=account.id.hex,
            symbol=row.symbol,
            ledger=ledger,
            positions={row.symbol: position},
            open_orders=open_orders,
        )

        bars_to_process = bars if bars is not None else _BARS_PER_SPEED.get(row.speed, 1)
        processed = 0
        for _ in range(max(bars_to_process, 0)):
            bar = replay_engine.step(state)
            if bar is None:
                break
            processed += 1

        demo_repo.apply_position_to_row(position, position_row)
        await demo_repo.save_ledger(session, account.id, ledger)

        all_touched_orders = {o.order_id: o for o in orders_before}
        all_touched_orders.update(state.open_orders)
        for order in all_touched_orders.values():
            await demo_repo.save_order(session, order)
        for fill in state.fills:
            await demo_repo.save_fill(session, fill)
        for entry in state.journal:
            entry_with_account = (
                entry.model_copy(update={"account_id": account.id.hex})
                if entry.account_id is None
                else entry
            )
            await demo_repo.save_demo_trade(session, entry_with_account)

        if state.equity_curve:
            last_time, last_value = state.equity_curve[-1]
            snapshot = ledger.snapshot(
                positions=[position] if position.is_open else [],
                current_prices={
                    row.symbol: candles[min(replay_engine.cursor_index, len(candles) - 1)].close
                },
            )
            await demo_repo.save_portfolio_snapshot(session, account.id, snapshot)

        row.cursor_index = replay_engine.cursor_index
        row.status = "completed" if replay_engine.is_finished else "paused"
        await demo_repo.record_execution_event(
            session,
            account_id=account.id,
            event_type="replay_advanced",
            payload={
                "replay_id": str(row.id),
                "bars_processed": processed,
                "cursor_index": row.cursor_index,
            },
        )
        await session.commit()

        return {
            "status": row.status,
            "cursor_index": row.cursor_index,
            "progress_pct": str(replay_engine.progress_pct),
            "bars_processed": processed,
            "fills": len(state.fills),
            "trades": len(state.journal),
        }
