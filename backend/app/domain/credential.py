"""Domain enums for the Secure API Credential Vault.

`SupportedExchange` is intentionally not a DB-level enum type: adding an
exchange is an application-layer registry change, never a migration, per
ARCHITECTURE.md §5 ("adding a new exchange must never require changes to
[...] code" outside the exchange's own module) and this phase's requirement
to support CoinDCX/Binance/Kraken/Coinbase/Bybit/OKX without changing the
vault architecture.
"""

from __future__ import annotations

from enum import StrEnum


class SupportedExchange(StrEnum):
    COINDCX = "coindcx"
    BINANCE = "binance"
    KRAKEN = "kraken"
    COINBASE = "coinbase"
    BYBIT = "bybit"
    OKX = "okx"


class CredentialStatus(StrEnum):
    ACTIVE = "active"
    ROTATED = "rotated"
    REVOKED = "revoked"


class CredentialAuditAction(StrEnum):
    CREATED = "created"
    ROTATED = "rotated"
    REVOKED = "revoked"
    ACCESSED = "accessed"
    VALIDATED = "validated"
    VALIDATION_FAILED = "validation_failed"
