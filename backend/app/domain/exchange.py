"""Canonical, exchange-neutral account/connection models.

Read-only by construction — there is no model here representing an order,
fill, or any money-moving action. See app/exchanges/base.py for the
architectural read-only boundary.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, ConfigDict, field_validator


class CanonicalModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ExchangeBalance(CanonicalModel):
    currency: str
    available: Decimal
    locked: Decimal = Decimal(0)

    @property
    def total(self) -> Decimal:
        return self.available + self.locked

    @field_validator("available", "locked")
    @classmethod
    def _non_negative(cls, v: Decimal) -> Decimal:
        if v < 0:
            raise ValueError("balance fields must be non-negative")
        return v


class ExchangeAccount(CanonicalModel):
    exchange: str
    account_id: str | None = None
    email: str | None = None
    status: str = "unknown"
    balances: list[ExchangeBalance] = []
    synced_at: dt.datetime

    @field_validator("synced_at")
    @classmethod
    def _tz_aware(cls, v: dt.datetime) -> dt.datetime:
        if v.tzinfo is None:
            return v.replace(tzinfo=dt.UTC)
        return v.astimezone(dt.UTC)


class ConnectivityState(str, Enum):
    CONNECTED = "connected"
    DISCONNECTED = "disconnected"
    RECONNECTING = "reconnecting"
    BACKOFF = "backoff"
    DEGRADED = "degraded"
    UNKNOWN = "unknown"


class ExchangeConnectionStatus(CanonicalModel):
    exchange: str
    rest_state: ConnectivityState = ConnectivityState.UNKNOWN
    websocket_state: ConnectivityState = ConnectivityState.UNKNOWN
    authenticated: bool = False
    last_successful_sync: dt.datetime | None = None
    last_error: str | None = None
    last_error_at: dt.datetime | None = None
    reconnect_attempts: int = 0

    @property
    def is_healthy(self) -> bool:
        return self.rest_state == ConnectivityState.CONNECTED and self.websocket_state in (
            ConnectivityState.CONNECTED,
            ConnectivityState.UNKNOWN,
        )
