"""Request/response schemas for the Secure API Credential Vault.

Plaintext secrets appear only in write requests, never in any response —
enforced by these schemas never including the ciphertext/plaintext fields.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.domain.credential import SupportedExchange
from app.schemas.common import ORMModel


class CredentialCreateRequest(BaseModel):
    exchange_name: SupportedExchange
    label: str = Field(default="default", max_length=100)
    api_key: str = Field(min_length=1, max_length=4096)
    api_secret: str = Field(min_length=1, max_length=4096)
    api_passphrase: str | None = Field(default=None, max_length=4096)


class CredentialRotateRequest(BaseModel):
    api_key: str = Field(min_length=1, max_length=4096)
    api_secret: str = Field(min_length=1, max_length=4096)
    api_passphrase: str | None = Field(default=None, max_length=4096)


class CredentialResponse(ORMModel):
    id: uuid.UUID
    exchange_name: str
    label: str
    version: int
    status: str
    is_active: bool
    masked_api_key: str
    last_validated_at: datetime | None
    last_validation_ok: bool | None
    created_at: datetime
    rotated_at: datetime | None


class CredentialValidationResponse(BaseModel):
    valid: bool
    message: str
