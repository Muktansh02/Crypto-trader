"""Portfolio accounting: virtual ledger (cash), position engine (assets),
and P&L computation — spot-only (task spec §"Portfolio Engine": "Do NOT
implement leveraged/margin trading... For now: SPOT ONLY.").

Asset holdings are represented exactly once, by `Position` — there is no
separate "asset balance" ledger to keep in sync (DATABASE.md guidance:
"Do not blindly create duplicates if equivalent entities already exist").
The virtual ledger only ever holds base-currency cash.
"""
