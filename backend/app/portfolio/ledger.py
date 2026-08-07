"""Virtual ledger — the demo wallet's cash accounting (task spec §"Demo
Wallet"). Concurrency note: callers (the demo account service) are
responsible for holding the account's row-level DB lock / running inside a
single transaction for the duration of a ledger mutation, so "two fills
cannot corrupt the same portfolio" (task spec §"Concurrency") — this class
itself is not thread-safe in isolation, by design (it mirrors one account's
state for the lifetime of one request).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from app.domain.trading import DemoWalletState, Position, utcnow
from app.portfolio.pnl import return_pct


class InsufficientBalanceError(Exception):
    pass


@dataclass
class VirtualLedger:
    account_id: str
    base_currency: str
    initial_capital: Decimal
    available_balance: Decimal
    locked_balance: Decimal = Decimal(0)
    realized_pnl_total: Decimal = Decimal(0)
    fees_paid_total: Decimal = Decimal(0)
    locked_asset_quantities: dict[str, Decimal] = field(default_factory=dict)

    @classmethod
    def new_account(
        cls, account_id: str, base_currency: str, initial_capital: Decimal
    ) -> VirtualLedger:
        if initial_capital <= 0:
            raise ValueError("initial_capital must be positive")
        return cls(
            account_id=account_id,
            base_currency=base_currency,
            initial_capital=initial_capital,
            available_balance=initial_capital,
        )

    # --- cash ---

    def debit_cash(self, amount: Decimal) -> None:
        if amount < 0:
            raise ValueError("amount must be non-negative")
        if amount > self.available_balance:
            raise InsufficientBalanceError(
                f"insufficient available balance: have {self.available_balance}, need {amount}"
            )
        self.available_balance -= amount

    def credit_cash(self, amount: Decimal) -> None:
        if amount < 0:
            raise ValueError("amount must be non-negative")
        self.available_balance += amount

    def lock_cash(self, amount: Decimal) -> None:
        self.debit_cash(amount)
        self.locked_balance += amount

    def unlock_cash(self, amount: Decimal) -> None:
        if amount > self.locked_balance:
            raise ValueError(f"cannot unlock {amount} — only {self.locked_balance} locked")
        self.locked_balance -= amount
        self.available_balance += amount

    # --- asset locking (reserves quantity against open SELL orders) ---

    def locked_asset_quantity(self, symbol: str) -> Decimal:
        return self.locked_asset_quantities.get(symbol, Decimal(0))

    def lock_asset(self, symbol: str, quantity: Decimal) -> None:
        self.locked_asset_quantities[symbol] = self.locked_asset_quantity(symbol) + quantity

    def unlock_asset(self, symbol: str, quantity: Decimal) -> None:
        current = self.locked_asset_quantity(symbol)
        if quantity > current:
            raise ValueError(f"cannot unlock {quantity} of {symbol} — only {current} locked")
        self.locked_asset_quantities[symbol] = current - quantity

    # --- P&L bookkeeping ---

    def record_fee(self, amount: Decimal) -> None:
        self.fees_paid_total += amount

    def record_realized_pnl(self, amount: Decimal) -> None:
        self.realized_pnl_total += amount

    # --- reporting ---

    def snapshot(
        self, *, positions: list[Position], current_prices: dict[str, Decimal]
    ) -> DemoWalletState:
        asset_value = Decimal(0)
        unrealized = Decimal(0)
        for position in positions:
            if not position.is_open:
                continue
            price = current_prices.get(position.symbol)
            if price is None:
                continue
            asset_value += position.market_value(price)
            unrealized += position.unrealized_pnl(price)

        cash_value = self.available_balance + self.locked_balance
        portfolio_value = cash_value + asset_value
        total_return = portfolio_value - self.initial_capital

        return DemoWalletState(
            account_id=self.account_id,
            base_currency=self.base_currency,
            available_balance=self.available_balance,
            locked_balance=self.locked_balance,
            cash_value=cash_value,
            asset_value=asset_value,
            portfolio_value=portfolio_value,
            unrealized_pnl=unrealized,
            realized_pnl=self.realized_pnl_total,
            fees_paid_total=self.fees_paid_total,
            total_return=total_return,
            return_pct=return_pct(total_return=total_return, initial_capital=self.initial_capital),
            as_of=utcnow(),
        )
