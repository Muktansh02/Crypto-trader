"""Aggregates all v1 routers under a single APIRouter, mounted at
`settings.API_V1_PREFIX` in `app.main`.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import admin, auth, credentials, health, settings, users

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(settings.router)
api_router.include_router(credentials.router)
api_router.include_router(admin.router)
