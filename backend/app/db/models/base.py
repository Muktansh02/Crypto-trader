"""Declarative base and shared mixins for all ORM models.

Conventions (CLAUDE.md §5 / DATABASE.md §2):
- Tables: ``snake_case``, plural.
- Primary key: ``id``, server-generated UUID.
- Foreign keys: ``<referenced_table_singular>_id``.
- Timestamps: ``created_at`` / ``updated_at``, ``timestamptz``, UTC, server-generated.
"""

from __future__ import annotations

import enum
import re
import uuid
from datetime import datetime

from sqlalchemy import DateTime, Enum, MetaData, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.db.models import enums as domain_enums

# Explicit naming convention so every constraint gets a deterministic name —
# required for Alembic autogenerate to produce stable, diffable migrations
# and for constraints to be droppable/alterable by name later.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


def _pg_enum_name(enum_cls: type[enum.Enum]) -> str:
    """`TradingMode` -> `trading_mode`, `AIAnalysisStance` -> `ai_analysis_stance`
    (acronym-aware camel-to-snake for the native Postgres ENUM type name)."""
    name = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", enum_cls.__name__)
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
    return name.lower()


def _native_enum(enum_cls: type[enum.Enum]) -> Enum:
    """Native Postgres ENUM storing member *values* (e.g. `'demo'`), not
    member *names* (`'DEMO'`) — SQLAlchemy defaults to names, which silently
    breaks every `server_default=text(f"'{SomeEnum.X.value}'")` in this
    package and every plain string comparison (`mode == "demo"`) elsewhere.
    """
    return Enum(
        enum_cls,
        name=_pg_enum_name(enum_cls),
        values_callable=lambda cls: [member.value for member in cls],
    )


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map = {
        # Every bare `Mapped[datetime]` column defaults to `timestamptz`, not
        # `timestamp` — DATABASE.md §2 requires UTC-aware timestamps
        # everywhere, and asyncpg outright rejects a tz-aware Python
        # `datetime` against a naive `TIMESTAMP WITHOUT TIME ZONE` column.
        datetime: DateTime(timezone=True),
        domain_enums.TradingMode: _native_enum(domain_enums.TradingMode),
        domain_enums.WalletType: _native_enum(domain_enums.WalletType),
        domain_enums.OrderSide: _native_enum(domain_enums.OrderSide),
        domain_enums.OrderType: _native_enum(domain_enums.OrderType),
        domain_enums.OrderStatus: _native_enum(domain_enums.OrderStatus),
        domain_enums.PositionStatus: _native_enum(domain_enums.PositionStatus),
        domain_enums.StrategyStatus: _native_enum(domain_enums.StrategyStatus),
        domain_enums.NotificationChannel: _native_enum(domain_enums.NotificationChannel),
        domain_enums.NotificationStatus: _native_enum(domain_enums.NotificationStatus),
        domain_enums.TradingSessionStatus: _native_enum(domain_enums.TradingSessionStatus),
        domain_enums.ExecutionLogLevel: _native_enum(domain_enums.ExecutionLogLevel),
        domain_enums.TestRunType: _native_enum(domain_enums.TestRunType),
        domain_enums.TestRunStatus: _native_enum(domain_enums.TestRunStatus),
        domain_enums.AIAnalysisStance: _native_enum(domain_enums.AIAnalysisStance),
    }


class UUIDPKMixin:
    """Server-generated UUID primary key, per DATABASE.md §2."""

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )


class TimestampMixin:
    """`created_at` / `updated_at`, always UTC `timestamptz`, server-managed."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=text("now()"),
        onupdate=text("now()"),
        nullable=False,
    )


class CreatedAtMixin:
    """`created_at` only — for append-only tables (logs, audit trail) where
    an `updated_at` would wrongly imply rows are ever mutated in place."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
