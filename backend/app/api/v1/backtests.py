"""Backtesting API (task spec §"Backtesting Foundation", §"API")."""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.db.models import Backtest, User
from app.domain.market import CandleInterval
from app.services.backtest_service import BacktestNotFoundError, BacktestService

router = APIRouter(prefix="/backtests", tags=["backtests"])


def _service(request: Request) -> BacktestService:
    return request.app.state.backtest_service


class RunBacktestRequest(BaseModel):
    symbol: str = Field(min_length=1)
    interval: CandleInterval
    start: dt.datetime
    end: dt.datetime
    initial_capital: Decimal = Field(gt=0)
    exchange: str = "coindcx"
    base_currency: str = "USDT"
    name: str | None = None
    synthetic_spread_pct: Decimal = Field(default=Decimal("0.0005"), ge=0)
    max_position_size_pct: Decimal = Field(default=Decimal("20"), gt=0, le=100)
    max_open_positions: int = Field(default=10, gt=0)
    max_capital_deployed_pct: Decimal = Field(default=Decimal("100"), gt=0, le=100)


def _backtest_summary(row: Backtest) -> dict:
    return {
        "id": str(row.id),
        "name": row.name,
        "symbol": row.symbol,
        "interval": row.interval,
        "exchange": row.exchange,
        "base_currency": row.base_currency,
        "start_time": row.start_time.isoformat(),
        "end_time": row.end_time.isoformat(),
        "initial_capital": str(row.initial_capital),
        "final_capital": str(row.final_capital) if row.final_capital is not None else None,
        "status": row.status,
        "dataset_version": row.dataset_version,
        "strategy_version": row.strategy_version,
        "config_version": row.config_version,
        "fee_model_version": row.fee_model_version,
        "slippage_model_version": row.slippage_model_version,
        "execution_model_version": row.execution_model_version,
        "software_version": row.software_version,
        "total_return_pct": str(row.total_return_pct) if row.total_return_pct is not None else None,
        "max_drawdown_pct": str(row.max_drawdown_pct) if row.max_drawdown_pct is not None else None,
        "sharpe_ratio": str(row.sharpe_ratio) if row.sharpe_ratio is not None else None,
        "sortino_ratio": str(row.sortino_ratio) if row.sortino_ratio is not None else None,
        "calmar_ratio": str(row.calmar_ratio) if row.calmar_ratio is not None else None,
        "win_rate": str(row.win_rate) if row.win_rate is not None else None,
        "profit_factor": str(row.profit_factor) if row.profit_factor is not None else None,
        "num_trades": row.num_trades,
        "warnings": row.warnings,
        "created_at": row.created_at.isoformat(),
        "completed_at": row.completed_at.isoformat() if row.completed_at else None,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def run_backtest(
    request: Request,
    body: RunBacktestRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    from app.execution.demo_engine import RiskLimits

    try:
        row, result = await _service(request).run_backtest(
            db,
            user,
            symbol=body.symbol,
            interval=body.interval,
            start=body.start,
            end=body.end,
            initial_capital=body.initial_capital,
            exchange=body.exchange,
            base_currency=body.base_currency,
            name=body.name,
            synthetic_spread_pct=body.synthetic_spread_pct,
            limits=RiskLimits(
                max_position_size_pct=body.max_position_size_pct,
                max_open_positions=body.max_open_positions,
                max_capital_deployed_pct=body.max_capital_deployed_pct,
            ),
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return {
        "backtest": _backtest_summary(row),
        "metrics": {
            k: (str(v) if isinstance(v, Decimal) else v)
            for k, v in (result.metrics.__dict__ if result.metrics else {}).items()
        },
    }


@router.get("")
async def list_backtests(
    request: Request, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> dict:
    rows = await _service(request).list_backtests(db, user)
    return {"backtests": [_backtest_summary(r) for r in rows]}


@router.get("/{backtest_id}")
async def get_backtest(
    request: Request,
    backtest_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    try:
        row, trades, equity_curve = await _service(request).get_backtest_detail(
            db, user, backtest_id
        )
    except BacktestNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    return {
        "backtest": _backtest_summary(row),
        "trades": [
            {
                "id": str(t.id),
                "symbol": t.symbol,
                "side": t.side,
                "order_type": t.order_type,
                "entry_price": str(t.entry_price),
                "exit_price": str(t.exit_price),
                "quantity": str(t.quantity),
                "gross_pnl": str(t.gross_pnl),
                "fees": str(t.fees),
                "slippage": str(t.slippage),
                "net_pnl": str(t.net_pnl),
                "opened_at": t.opened_at.isoformat(),
                "closed_at": t.closed_at.isoformat(),
                "reason": t.reason,
            }
            for t in trades
        ],
        "equity_curve": [
            {"time": p.time.isoformat(), "portfolio_value": str(p.portfolio_value)}
            for p in equity_curve
        ],
    }
