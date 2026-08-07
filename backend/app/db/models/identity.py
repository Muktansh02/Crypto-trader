"""Users, RBAC (roles), and per-user dashboard preferences."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import Base, TimestampMixin, UUIDPKMixin

# Valid email shape at the DB layer — a coarse guard, not full RFC 5322
# validation (that belongs in the Pydantic schema at the API boundary).
_EMAIL_CHECK = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


class User(UUIDPKMixin, TimestampMixin, Base):
    """Authentication identity. One row per human account holder.

    Password is never stored reversibly (Argon2 hash only, see
    `app.core.security.hash_password`). Exchange credentials live on
    `ApiCredential`, never here.
    """

    __tablename__ = "users"
    __table_args__ = (CheckConstraint(f"email ~* '{_EMAIL_CHECK}'", name="valid_email_format"),)

    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str | None] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    mfa_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    mfa_secret_encrypted: Mapped[str | None] = mapped_column(Text)
    last_login_at: Mapped[datetime | None]

    roles: Mapped[list[UserRole]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    dashboard_preference: Mapped[DashboardPreference | None] = relationship(
        back_populates="user", cascade="all, delete-orphan", uselist=False
    )

    def __repr__(self) -> str:  # pragma: no cover - debug aid only
        return f"User(id={self.id!s}, email={self.email!r})"


class Role(UUIDPKMixin, Base):
    """RBAC role. Seeded with `admin`/`trader`/`viewer` (CLAUDE.md §5) but a
    plain unique `name` rather than a native enum, so operators can add a
    role (e.g. `auditor`) without a schema migration."""

    __tablename__ = "roles"

    name: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)


class UserRole(Base):
    """Many-to-many join, `users` <-> `roles`.

    Composite primary key (no surrogate `id`) is the standard, correct shape
    for a pure association table — see DATABASE.md §2 for the documented
    exception to the "every table has an `id` PK" convention.
    """

    __tablename__ = "user_roles"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    role_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True
    )
    granted_at: Mapped[datetime] = mapped_column(server_default=text("now()"), nullable=False)

    user: Mapped[User] = relationship(back_populates="roles")
    role: Mapped[Role] = relationship()


class DashboardPreference(UUIDPKMixin, TimestampMixin, Base):
    """One-to-one per-user UI configuration (layout, theme, timezone)."""

    __tablename__ = "dashboard_preferences"
    __table_args__ = (UniqueConstraint("user_id", name="uq_dashboard_preferences_user_id"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    theme: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'system'"))
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, server_default=text("'UTC'"))
    layout: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    widgets: Mapped[dict | None] = mapped_column(JSONB)

    user: Mapped[User] = relationship(back_populates="dashboard_preference")
