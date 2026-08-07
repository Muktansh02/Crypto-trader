"""Pure domain enums/entities for users and RBAC — no framework/DB imports.

Per ARCHITECTURE.md §4: the domain layer is unit-testable with plain Python.
"""

from __future__ import annotations

from enum import StrEnum


class UserStatus(StrEnum):
    PENDING_VERIFICATION = "pending_verification"
    ACTIVE = "active"
    SUSPENDED = "suspended"
    DEACTIVATED = "deactivated"


class RoleName(StrEnum):
    ADMIN = "admin"
    TRADER = "trader"
    VIEWER = "viewer"


class Permission(StrEnum):
    """Fine-grained permission codes. Roles are bundles of these (seeded in
    `app/db/seed.py`), so authorization checks are always permission-based,
    never role-name string comparisons scattered through the codebase.
    """

    USERS_READ_SELF = "users:read_self"
    USERS_WRITE_SELF = "users:write_self"
    USERS_READ_ANY = "users:read_any"
    USERS_WRITE_ANY = "users:write_any"
    USERS_SUSPEND = "users:suspend"

    SETTINGS_READ_SELF = "settings:read_self"
    SETTINGS_WRITE_SELF = "settings:write_self"

    CREDENTIALS_READ_SELF = "credentials:read_self"
    CREDENTIALS_WRITE_SELF = "credentials:write_self"

    ADMIN_MANAGE_ROLES = "admin:manage_roles"
    ADMIN_MANAGE_PERMISSIONS = "admin:manage_permissions"
    AUDIT_READ = "audit:read"


# Default role -> permission bundle, seeded at migration time. Roles remain
# DB-editable afterwards (admin foundation requirement) — this is only the
# initial grant.
DEFAULT_ROLE_PERMISSIONS: dict[RoleName, tuple[Permission, ...]] = {
    RoleName.VIEWER: (
        Permission.USERS_READ_SELF,
        Permission.USERS_WRITE_SELF,
        Permission.SETTINGS_READ_SELF,
        Permission.SETTINGS_WRITE_SELF,
        Permission.CREDENTIALS_READ_SELF,
    ),
    RoleName.TRADER: (
        Permission.USERS_READ_SELF,
        Permission.USERS_WRITE_SELF,
        Permission.SETTINGS_READ_SELF,
        Permission.SETTINGS_WRITE_SELF,
        Permission.CREDENTIALS_READ_SELF,
        Permission.CREDENTIALS_WRITE_SELF,
    ),
    RoleName.ADMIN: tuple(Permission),
}
