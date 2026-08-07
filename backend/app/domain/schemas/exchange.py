from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import Field

from app.db.models.enums import TradingMode
from app.domain.schemas.common import IDTimestampMixin, ORMModel


class ExchangeAccountCreate(ORMModel):
    exchange_name: str = Field(min_length=1, max_length=50)
    display_name: str = Field(min_length=1, max_length=100)
    default_mode: TradingMode = TradingMode.DEMO


class ExchangeAccountRead(IDTimestampMixin, ORMModel):
    user_id: uuid.UUID
    exchange_name: str
    display_name: str
    default_mode: TradingMode
    is_active: bool


class ApiCredentialCreate(ORMModel):
    """Plaintext key/secret in, only for the instant it takes the service
    layer to encrypt via `CredentialCipher` — never persisted or logged raw
    (SECURITY.md §2)."""

    exchange_name: str = Field(min_length=1, max_length=50)
    api_key: str = Field(min_length=1)
    api_secret: str = Field(min_length=1)
    passphrase: str | None = None
    scopes: list[str] | None = None


class ApiCredentialRead(IDTimestampMixin, ORMModel):
    """Deliberately excludes every `*_encrypted` field — a credential read
    never returns key material, encrypted or not (SECURITY.md §2)."""

    exchange_account_id: uuid.UUID
    exchange_name: str
    encryption_key_version: str
    scopes: list[str] | None
    rotated_at: datetime | None
    last_used_at: datetime | None
