"""Typed exchange error hierarchy.

Rule: raw exchange errors (HTTP bodies, exchange-native error codes) are never
propagated to the frontend or logged verbatim with credentials attached — every
adapter maps exchange-native failures into one of these before they leave the
`exchanges/` package. See SECURITY.md and CLAUDE.md coding standards.
"""

from __future__ import annotations


class ExchangeError(Exception):
    """Base class for all exchange-adapter errors."""

    def __init__(self, message: str, *, exchange: str = "unknown", details: dict | None = None):
        super().__init__(message)
        self.message = message
        self.exchange = exchange
        self.details = details or {}

    def to_public_dict(self) -> dict:
        """Safe-for-API-response representation — never includes raw provider
        payloads or credentials, only whatever was explicitly whitelisted into
        `details` by the raising code."""
        return {
            "error": self.__class__.__name__,
            "message": self.message,
            "exchange": self.exchange,
        }


class AuthenticationError(ExchangeError):
    """Signing/credentials rejected by the exchange, or credentials missing/invalid."""


class RateLimitError(ExchangeError):
    def __init__(self, message: str, *, retry_after_seconds: float | None = None, **kwargs):
        super().__init__(message, **kwargs)
        self.retry_after_seconds = retry_after_seconds


class NetworkError(ExchangeError):
    """Transport-level failure (DNS, connection refused/reset, TLS)."""


class TimeoutError(ExchangeError):  # noqa: A001 - intentional domain-specific shadow
    """Request exceeded the configured timeout."""


class InvalidResponseError(ExchangeError):
    """Response could not be parsed or did not match the expected schema."""


class MarketNotFoundError(ExchangeError):
    def __init__(self, symbol: str, **kwargs):
        super().__init__(f"market not found: {symbol}", **kwargs)
        self.symbol = symbol


class ConnectionError(ExchangeError):  # noqa: A001
    """Adapter-level connection/session failure (REST client init, handshake)."""


class WebSocketError(ExchangeError):
    """WebSocket transport, subscription, or protocol failure."""


class DataValidationError(ExchangeError):
    """Incoming market/account data failed validation and was quarantined."""

    def __init__(self, message: str, *, field: str | None = None, value=None, **kwargs):
        super().__init__(message, **kwargs)
        self.field = field
        self.value = value


class AccountSyncError(ExchangeError):
    """Authenticated account info/balance synchronization failed."""


class CircuitBreakerOpenError(ExchangeError):
    """Request rejected because the circuit breaker for this endpoint is open."""
