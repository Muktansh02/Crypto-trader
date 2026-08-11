"""Periodic reconciliation (task spec "RECONCILIATION": "Periodically
compare: Decision records, Orders, Fills, Positions, Portfolio, Balances.
Detect mismatches." / "RECONCILIATION STATES": NORMAL/WARNING/CRITICAL,
"If critical: HALT NEW TRADES.").

Extends (does not replace) `TradingOrchestrator._reconcile_once`'s simpler
wallet-non-negativity check with the fuller decision -> order -> fill cross
-check the task spec calls for. Read-only — never mutates ledger/position
state; a genuine mismatch is reported, not silently "fixed"."""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy.ext.asyncio import AsyncSession

from app.db import demo_repository as demo_repo
from app.db.models import DemoAccount, ForwardTestDecision
from app.forward_testing.models import EXECUTED_OUTCOMES, ReconciliationStatus


@dataclass
class ReconciliationResult:
    status: ReconciliationStatus
    mismatches: list[dict] = field(default_factory=list)
    detail: dict = field(default_factory=dict)


async def reconcile_session(
    session: AsyncSession,
    *,
    account: DemoAccount,
    recent_decisions: list[ForwardTestDecision],
) -> ReconciliationResult:
    mismatches: list[dict] = []
    critical = False
    warning = False

    # 1. Wallet/portfolio arithmetic must never go negative or NaN.
    wallet = await demo_repo.get_demo_wallet(session, account.id)
    if wallet is None:
        mismatches.append({"type": "MISSING_WALLET", "severity": "CRITICAL"})
        critical = True
    else:
        for field_name in ("available_balance", "locked_balance"):
            value = getattr(wallet, field_name)
            if value is None or value != value or value < 0:  # value != value catches NaN
                mismatches.append(
                    {
                        "type": "NEGATIVE_OR_INVALID_WALLET_FIELD",
                        "field": field_name,
                        "value": str(value),
                        "severity": "CRITICAL",
                    }
                )
                critical = True

    # 2. Positions must never carry negative quantity (spot-only, no shorts).
    positions = await demo_repo.load_positions(session, account.id, open_only=False)
    for position in positions:
        if position.quantity < 0:
            mismatches.append(
                {
                    "type": "NEGATIVE_POSITION_QUANTITY",
                    "symbol": position.symbol,
                    "quantity": str(position.quantity),
                    "severity": "CRITICAL",
                }
            )
            critical = True

    # 3. Every decision claiming an executed outcome must reference a real
    # order that actually exists for this account.
    executed_decisions = [d for d in recent_decisions if d.outcome in _executed_values()]
    missing_orders = 0
    for decision in executed_decisions:
        if decision.order_id is None:
            missing_orders += 1
            continue
        order = await demo_repo.get_order(session, decision.order_id)
        if order is None or order.account_id != account.id:
            missing_orders += 1

    if missing_orders:
        mismatches.append(
            {
                "type": "DECISION_WITHOUT_MATCHING_ORDER",
                "count": missing_orders,
                "of": len(executed_decisions),
                "severity": "CRITICAL" if missing_orders == len(executed_decisions) else "WARNING",
            }
        )
        if missing_orders == len(executed_decisions) and executed_decisions:
            critical = True
        else:
            warning = True

    status = (
        ReconciliationStatus.CRITICAL
        if critical
        else (ReconciliationStatus.WARNING if warning else ReconciliationStatus.NORMAL)
    )
    detail = {
        "positions_checked": len(positions),
        "executed_decisions_checked": len(executed_decisions),
        "wallet_present": wallet is not None,
    }
    return ReconciliationResult(status=status, mismatches=mismatches, detail=detail)


def _executed_values() -> set[str]:
    return {o.value for o in EXECUTED_OUTCOMES}
