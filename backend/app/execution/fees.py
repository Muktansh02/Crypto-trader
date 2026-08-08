"""Configurable fee model (task spec §"Fees").

No fee percentage is hard-coded into execution logic — everything routes
through `FeeSchedule.resolve()`. The default rates below are a documented,
clearly-labeled *placeholder* (a typical 0.1%/0.1% maker/taker spot rate),
not a verified CoinDCX published schedule — CoinDCX's own documentation site
was unreachable in earlier sessions (DECISIONS.md ADR-009 precedent) and was
not re-attempted here since this phase's scope is the simulation
*architecture*, not a live fee-schedule sync job. Operators must override
`FeeSchedule` with CoinDCX's actual current schedule before trusting demo
P&L as a close proxy for live economics — see DECISIONS.md for this ADR.

Resolution priority (most to least specific): strategy > account > market
(exchange+symbol) > exchange > platform default.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal


@dataclass(frozen=True)
class FeeRate:
    maker_bps: Decimal
    taker_bps: Decimal

    def rate_for(self, *, is_maker: bool) -> Decimal:
        return self.maker_bps if is_maker else self.taker_bps


DEFAULT_PLACEHOLDER_FEE_RATE = FeeRate(maker_bps=Decimal("10"), taker_bps=Decimal("10"))


@dataclass
class FeeSchedule:
    default: FeeRate = field(default_factory=lambda: DEFAULT_PLACEHOLDER_FEE_RATE)
    per_exchange: dict[str, FeeRate] = field(default_factory=dict)
    per_market: dict[str, FeeRate] = field(default_factory=dict)  # key: "exchange:symbol"
    per_account: dict[str, FeeRate] = field(default_factory=dict)
    per_strategy: dict[str, FeeRate] = field(default_factory=dict)

    def resolve(
        self,
        *,
        exchange: str,
        symbol: str,
        account_id: str | None = None,
        strategy_id: str | None = None,
    ) -> FeeRate:
        if strategy_id and strategy_id in self.per_strategy:
            return self.per_strategy[strategy_id]
        if account_id and account_id in self.per_account:
            return self.per_account[account_id]
        market_key = f"{exchange}:{symbol}"
        if market_key in self.per_market:
            return self.per_market[market_key]
        if exchange in self.per_exchange:
            return self.per_exchange[exchange]
        return self.default


class FeeModel:
    def __init__(self, schedule: FeeSchedule | None = None):
        self.schedule = schedule or FeeSchedule()

    def compute_fee(
        self,
        *,
        exchange: str,
        symbol: str,
        notional: Decimal,
        is_maker: bool,
        account_id: str | None = None,
        strategy_id: str | None = None,
    ) -> Decimal:
        if notional < 0:
            raise ValueError("notional must be non-negative")
        rate = self.schedule.resolve(
            exchange=exchange, symbol=symbol, account_id=account_id, strategy_id=strategy_id
        )
        bps = rate.rate_for(is_maker=is_maker)
        return (notional * bps) / Decimal(10_000)
