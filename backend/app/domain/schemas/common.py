"""Shared Pydantic building blocks for every domain schema.

`ORMModel` is the base for every `*Read` schema: `from_attributes=True` lets
it construct directly from a SQLAlchemy ORM instance (`Model.model_validate(orm_obj)`),
so repositories never need a manual dict-mapping step, and the schema is the
single place serialization shape is defined (CLAUDE.md §4 — layering).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class IDTimestampMixin(BaseModel):
    id: uuid.UUID
    created_at: datetime
    updated_at: datetime


class IDCreatedAtMixin(BaseModel):
    id: uuid.UUID
    created_at: datetime
