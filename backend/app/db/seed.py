"""Idempotent RBAC seed data: default roles and their permission bundles.

Run once at application startup (see `app.main` lifespan) and by the test
fixtures. Safe to call repeatedly — existing rows are left untouched.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.user import Permission, Role, RolePermission
from app.domain.user import DEFAULT_ROLE_PERMISSIONS


async def seed_roles_and_permissions(session: AsyncSession) -> None:
    permission_ids: dict[str, object] = {}

    all_permission_codes = {
        perm.value for perms in DEFAULT_ROLE_PERMISSIONS.values() for perm in perms
    }
    existing_permissions = (await session.execute(select(Permission))).scalars().all()
    for perm_row in existing_permissions:
        permission_ids[perm_row.code] = perm_row.id

    for code in sorted(all_permission_codes - set(permission_ids)):
        perm_row = Permission(code=code)
        session.add(perm_row)
        await session.flush()
        permission_ids[code] = perm_row.id

    existing_roles = {r.name: r for r in (await session.execute(select(Role))).scalars().all()}

    for role_name, permissions in DEFAULT_ROLE_PERMISSIONS.items():
        role = existing_roles.get(role_name.value)
        if role is None:
            role = Role(name=role_name.value)
            session.add(role)
            await session.flush()
            existing_roles[role_name.value] = role

        existing_grants = (
            (
                await session.execute(
                    select(RolePermission.permission_id).where(RolePermission.role_id == role.id)
                )
            )
            .scalars()
            .all()
        )
        granted_ids = set(existing_grants)
        for perm in permissions:
            perm_id = permission_ids[perm.value]
            if perm_id not in granted_ids:
                session.add(RolePermission(role_id=role.id, permission_id=perm_id))

    await session.commit()
