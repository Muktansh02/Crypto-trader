"""A lightweight, deterministic, event-driven backtest runner for the Phase 6
Strategy & Signal Intelligence Engine.

IMPORTANT SCOPE NOTE (see docs/strategy-engine.md "Known Limitations" and
ROADMAP.md Phase 7): this is NOT the full "Backtesting Engine" described in
ARCHITECTURE.md §12 — there is no vectorized mode, no job persistence, and
no Risk Engine gate (Phase 5 doesn't exist yet). It exists so Phase 6
strategies can be tested against historical data end-to-end, with realistic
transaction costs, as the task instructions require ("All testing must use:
Historical data ... Backtesting"). Phase 7 should absorb or replace this
runner rather than duplicate it — it already provides the no-look-ahead
windowing, cost model, and metrics integration Phase 7 needs.

No-look-ahead is structural here, not just discipline: at step i the
strategy only ever receives a `MarketDataWindow` built from
`candles[: i + 1]` (see `MarketDataWindow`'s own validation, which rejects a
window whose candles run past `as_of`), and any resulting trade fills at the
**next** candle's open — never the signal candle's own close.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from app.domain.position import PositionSide, PositionState
from app.domain.signal import MarketRegime, Signal, SignalAction
from app.strategies.base import IStrategy, StrategyContext
from app.strategies.filters import FilterConfig, SignalFilterChain
from app.strategies.market_types import Candle, MarketDataWindow, Timeframe
from app.strategies.metrics import ClosedTrade, StrategyMetrics, compute_metrics
from app.strategies.regime import detect_regime


@dataclass(frozen=True)
class TransactionCostConfig:
    """Modeled per ARCHITECTURE.md §12 ("fills, slippage, and fees") and the
    task's "Transaction Cost Realism" requirement — backtest PnL is always
    net of these, never gross."""

    fee_bps: float = 10.0
    slippage_bps: float = 5.0


@dataclass(frozen=True)
class BacktestConfig:
    starting_equity: float = 10_000.0
    capital_fraction_per_trade: float = 1.0
    costs: TransactionCostConfig = field(default_factory=TransactionCostConfig)
    filter_config: FilterConfig | None = None
    periods_per_year: float = 365.0  # override for the timeframe under test


@dataclass(frozen=True)
class BacktestResult:
    strategy_id: str
    strategy_version: str
    market: str
    timeframe: Timeframe
    trades: tuple[ClosedTrade, ...]
    signals: tuple[Signal, ...]
    equity_curve: tuple[float, ...]
    equity_timestamps: tuple[datetime, ...]
    metrics: StrategyMetrics


def run_backtest(
    strategy: IStrategy,
    candles: list[Candle],
    *,
    market: str,
    timeframe: Timeframe,
    config: BacktestConfig | None = None,
) -> BacktestResult:
    if len(candles) < strategy.min_history_candles + 2:
        raise ValueError(
            f"need at least {strategy.min_history_candles + 2} candles "
            f"(warm-up + 1 signal bar + 1 fill bar), got {len(candles)}"
        )
    cfg = config or BacktestConfig()
    filter_chain = SignalFilterChain(
        cfg.filter_config
        or FilterConfig(
            min_history_candles=strategy.min_history_candles,
            compatible_regimes=strategy.preferred_regimes,
        )
    )

    strategy.initialize()

    cash = cfg.starting_equity
    position = PositionState(market=market)
    open_trade: _OpenTrade | None = None

    equity_curve: list[float] = []
    equity_timestamps: list[datetime] = []
    all_signals: list[Signal] = []
    closed_trades: list[ClosedTrade] = []

    start_index = strategy.min_history_candles - 1
    for i in range(start_index, len(candles) - 1):
        window = MarketDataWindow(
            market=market,
            timeframe=timeframe,
            as_of=candles[i].close_time,
            candles=tuple(candles[: i + 1]),
        )
        features = strategy.calculate_features(window)
        context = StrategyContext(
            as_of=window.as_of,
            primary_market=market,
            windows={timeframe: window},
            position=position,
            config=strategy.config,
        )
        raw_signal = strategy.generate_signal(context, features)
        filtered = filter_chain.apply(
            raw_signal, window=window, features=features, position=position
        )
        all_signals.append(filtered)

        fill_candle = candles[i + 1]
        regime = detect_regime(features).regime

        if filtered.action is SignalAction.BUY and position.is_flat:
            fill_price = fill_candle.open * (1 + cfg.costs.slippage_bps / 10_000)
            notional = cash * cfg.capital_fraction_per_trade
            quantity = notional / fill_price if fill_price else 0.0
            fee = notional * cfg.costs.fee_bps / 10_000
            slippage_cost = quantity * (fill_price - fill_candle.open)
            if quantity > 0 and cash >= notional + fee:
                cash -= notional + fee
                position = PositionState(
                    market=market,
                    side=PositionSide.LONG,
                    quantity=quantity,
                    average_entry_price=fill_price,
                    allocated_fraction=cfg.capital_fraction_per_trade,
                )
                open_trade = _OpenTrade(
                    entry_time=fill_candle.close_time,
                    entry_price=fill_price,
                    quantity=quantity,
                    entry_fee=fee,
                    entry_slippage=abs(slippage_cost),
                    regime_at_entry=regime,
                )

        elif filtered.action in (SignalAction.SELL, SignalAction.CLOSE) and not position.is_flat:
            fill_price = fill_candle.open * (1 - cfg.costs.slippage_bps / 10_000)
            proceeds = position.quantity * fill_price
            fee = proceeds * cfg.costs.fee_bps / 10_000
            slippage_cost = position.quantity * (fill_candle.open - fill_price)
            cash += proceeds - fee
            if open_trade is not None:
                closed_trades.append(
                    ClosedTrade(
                        market=market,
                        strategy_id=strategy.strategy_id,
                        strategy_version=strategy.strategy_version,
                        entry_time=open_trade.entry_time,
                        exit_time=fill_candle.close_time,
                        entry_price=open_trade.entry_price,
                        exit_price=fill_price,
                        quantity=open_trade.quantity,
                        fees_paid=open_trade.entry_fee + fee,
                        slippage_cost=open_trade.entry_slippage + abs(slippage_cost),
                        regime_at_entry=open_trade.regime_at_entry,
                    )
                )
            open_trade = None
            position = PositionState(market=market)

        mark_price = candles[i].close
        equity = cash + position.quantity * mark_price
        equity_curve.append(equity)
        equity_timestamps.append(window.as_of)

    period_returns: list[float] = [
        (equity_curve[i] - equity_curve[i - 1]) / equity_curve[i - 1]
        for i in range(1, len(equity_curve))
        if equity_curve[i - 1]
    ]

    metrics = compute_metrics(
        closed_trades,
        equity_curve=equity_curve,
        period_returns=period_returns,
        periods_per_year=cfg.periods_per_year,
        starting_equity=cfg.starting_equity,
        benchmark_candles=candles[start_index:],
    )

    return BacktestResult(
        strategy_id=strategy.strategy_id,
        strategy_version=strategy.strategy_version,
        market=market,
        timeframe=timeframe,
        trades=tuple(closed_trades),
        signals=tuple(all_signals),
        equity_curve=tuple(equity_curve),
        equity_timestamps=tuple(equity_timestamps),
        metrics=metrics,
    )


@dataclass(frozen=True)
class _OpenTrade:
    entry_time: datetime
    entry_price: float
    quantity: float
    entry_fee: float
    entry_slippage: float
    regime_at_entry: MarketRegime


def cash_benchmark_return_pct() -> float:
    """The trivial "do nothing" baseline — always 0%, included so every
    strategy evaluation is compared against it explicitly rather than
    implicitly assumed to beat it."""
    return 0.0
