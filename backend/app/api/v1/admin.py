"""Admin foundation API: role management, permission management, user
activation/suspension, audit review. No admin UI in this phase — API only.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, get_db, require_permission
from app.db.models.user import User
from app.domain.user import Permission
from app.schemas.admin import (
    AdminUserResponse,
    AuditLogEntryResponse,
    RoleAssignmentRequest,
    UserStatusUpdateRequest,
)
from app.services.admin_service import AdminService

router = APIRouter(prefix="/admin", tags=["admin"])


def _to_response(user: User) -> AdminUserResponse:
    return AdminUserResponse(
        id=user.id,
        email=user.email,
        status=user.status,
        roles=[ur.role.name for ur in user.roles],
        created_at=user.created_at,
        last_login_at=user.last_login_at,
    )


@router.get(
    "/users",
    response_model=list[AdminUserResponse],
    dependencies=[require_permission(Permission.USERS_READ_ANY.value)],
)
async def list_users(
    db: Annotated[AsyncSession, Depends(get_db)], limit: int = 50, offset: int = 0
) -> list[AdminUserResponse]:
    service = AdminService(db)
    users = await service.list_users(limit=limit, offset=offset)
    return [_to_response(u) for u in users]


@router.put(
    "/users/{target_user_id}/status",
    response_model=AdminUserResponse,
    dependencies=[require_permission(Permission.USERS_SUSPEND.value)],
)
async def set_user_status(
    target_user_id: uuid.UUID,
    payload: UserStatusUpdateRequest,
    admin_user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> AdminUserResponse:
    service = AdminService(db)
    user = await service.set_user_status(
        actor_user_id=admin_user.id, target_user_id=target_user_id, status=payload.status
    )
    return _to_response(user)


@router.post(
    "/users/{target_user_id}/roles",
    response_model=AdminUserResponse,
    dependencies=[require_permission(Permission.ADMIN_MANAGE_ROLES.value)],
)
async def assign_role(
    target_user_id: uuid.UUID,
    payload: RoleAssignmentRequest,
    admin_user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> AdminUserResponse:
    service = AdminService(db)
    user = await service.assign_role(
        actor_user_id=admin_user.id, target_user_id=target_user_id, role_name=payload.role_name
    )
    return _to_response(user)


@router.delete(
    "/users/{target_user_id}/roles/{role_id}",
    response_model=AdminUserResponse,
    dependencies=[require_permission(Permission.ADMIN_MANAGE_ROLES.value)],
)
async def remove_role(
    target_user_id: uuid.UUID,
    role_id: uuid.UUID,
    admin_user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> AdminUserResponse:
    service = AdminService(db)
    user = await service.remove_role(
        actor_user_id=admin_user.id, target_user_id=target_user_id, role_id=role_id
    )
    return _to_response(user)


@router.get(
    "/audit-log",
    response_model=list[AuditLogEntryResponse],
    dependencies=[require_permission(Permission.AUDIT_READ.value)],
)
async def list_audit_log(
    db: Annotated[AsyncSession, Depends(get_db)], limit: int = 50, offset: int = 0
) -> list[AuditLogEntryResponse]:
    service = AdminService(db)
    entries = await service.list_audit_log(limit=limit, offset=offset)
    return [AuditLogEntryResponse.model_validate(e) for e in entries]
