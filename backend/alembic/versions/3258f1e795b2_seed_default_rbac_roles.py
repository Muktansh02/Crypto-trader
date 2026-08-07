"""seed default RBAC roles

Seeds `admin` / `trader` / `viewer` (CLAUDE.md §5, SECURITY.md §3). `roles`
is a plain data table, not a native enum (see app/db/models/identity.py), so
new roles can be inserted operationally later without another migration —
but these three are the platform's baseline and belong in schema history.

Revision ID: 3258f1e795b2
Revises: 4ded01b6751b
Create Date: 2026-08-07 05:25:21.314569

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "3258f1e795b2"
down_revision: str | Sequence[str] | None = "4ded01b6751b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

roles_table = sa.table(
    "roles",
    sa.column("id", UUID(as_uuid=True)),
    sa.column("name", sa.String),
    sa.column("description", sa.Text),
)

DEFAULT_ROLES = (
    (
        "admin",
        "Full platform access: user/role management, risk configuration, kill switch, all trading modes.",
    ),
    (
        "trader",
        "Can create/manage strategies and trade in Demo/Forward-Test/Live within their own accounts.",
    ),
    ("viewer", "Read-only access to dashboards, portfolio, and reports."),
)


def upgrade() -> None:
    conn = op.get_bind()
    for name, description in DEFAULT_ROLES:
        conn.execute(
            sa.text(
                "INSERT INTO roles (id, name, description) "
                "VALUES (gen_random_uuid(), :name, :description) "
                "ON CONFLICT (name) DO NOTHING"
            ),
            {"name": name, "description": description},
        )


def downgrade() -> None:
    conn = op.get_bind()
    for name, _ in DEFAULT_ROLES:
        conn.execute(sa.text("DELETE FROM roles WHERE name = :name"), {"name": name})
