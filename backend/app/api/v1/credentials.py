"""Secure API Credential Vault API.

No plaintext secret is ever returned by any endpoint here — only masked
previews and metadata. Decrypted retrieval (`VaultService.decrypt_for_use`)
is reserved for internal server-side use by future exchange adapters
(Phase 2), never exposed over HTTP.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, get_client_ip, get_db, get_encryptor
from app.core.encryption import EnvelopeEncryptor
from app.db.models.credential import ExchangeCredential
from app.schemas.credential import (
    CredentialCreateRequest,
    CredentialResponse,
    CredentialRotateRequest,
)
from app.services.vault_service import VaultService

router = APIRouter(prefix="/credentials", tags=["credentials"])


def _to_response(credential: ExchangeCredential) -> CredentialResponse:
    return CredentialResponse(
        id=credential.id,
        exchange_name=credential.exchange_name,
        label=credential.label,
        version=credential.version,
        status=credential.status,
        is_active=credential.is_active,
        masked_api_key=credential.masked_api_key,
        last_validated_at=credential.last_validated_at,
        last_validation_ok=credential.last_validation_ok,
        created_at=credential.created_at,
        rotated_at=credential.rotated_at,
    )


@router.get("", response_model=list[CredentialResponse])
async def list_credentials(
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db)],
    encryptor: Annotated[EnvelopeEncryptor, Depends(get_encryptor)],
) -> list[CredentialResponse]:
    service = VaultService(db, encryptor)
    credentials = await service.list_for_user(user.id)
    return [_to_response(c) for c in credentials]


@router.post("", response_model=CredentialResponse, status_code=201)
async def create_credential(
    payload: CredentialCreateRequest,
    user: CurrentUser,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    encryptor: Annotated[EnvelopeEncryptor, Depends(get_encryptor)],
) -> CredentialResponse:
    service = VaultService(db, encryptor)
    credential = await service.create(
        user_id=user.id,
        exchange_name=payload.exchange_name,
        label=payload.label,
        api_key=payload.api_key,
        api_secret=payload.api_secret,
        api_passphrase=payload.api_passphrase,
        ip_address=get_client_ip(request),
    )
    return _to_response(credential)


@router.post("/{credential_id}/rotate", response_model=CredentialResponse)
async def rotate_credential(
    credential_id: uuid.UUID,
    payload: CredentialRotateRequest,
    user: CurrentUser,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    encryptor: Annotated[EnvelopeEncryptor, Depends(get_encryptor)],
) -> CredentialResponse:
    service = VaultService(db, encryptor)
    credential = await service.rotate(
        user_id=user.id,
        credential_id=credential_id,
        api_key=payload.api_key,
        api_secret=payload.api_secret,
        api_passphrase=payload.api_passphrase,
        ip_address=get_client_ip(request),
    )
    return _to_response(credential)


@router.delete("/{credential_id}", status_code=204)
async def revoke_credential(
    credential_id: uuid.UUID,
    user: CurrentUser,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    encryptor: Annotated[EnvelopeEncryptor, Depends(get_encryptor)],
) -> None:
    service = VaultService(db, encryptor)
    await service.revoke(
        user_id=user.id, credential_id=credential_id, ip_address=get_client_ip(request)
    )
