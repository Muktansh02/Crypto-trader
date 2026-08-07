"""Declarative base for all ORM models.

Empty of models by design — this scaffold intentionally ships no tables.
Future model modules import `Base` from here and Alembic's `env.py` imports
`Base.metadata` for autogeneration.
"""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass
