from __future__ import annotations

import uuid
from decimal import Decimal

from pydantic import Field

from app.db.models.enums import WalletType
from app.domain.schemas.common import IDTimestampMixin, ORMModel


class WalletCreate(ORMModel):
    wallet_type: WalletType
    currency: str = Field(min_length=1, max_length=20)
    available_balance: Decimal = Field(default=Decimal(0), ge=0)
    locked_balance: Decimal = Field(default=Decimal(0), ge=0)


class WalletRead(IDTimestampMixin, ORMModel):
    exchange_account_id: uuid.UUID
    wallet_type: WalletType
    currency: str
    available_balance: Decimal
    locked_balance: Decimal
