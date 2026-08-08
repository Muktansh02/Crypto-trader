"""Standard API response envelope.

Every endpoint's success payload is wrapped in `APIResponse` and every error
is wrapped in `APIError` so API consumers can rely on one consistent shape
regardless of endpoint. See API_REFERENCE.md for the contract.
"""

from typing import Any, Generic, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class APIResponse(BaseModel, Generic[T]):
    success: bool = True
    data: T
    meta: dict[str, Any] | None = None


class APIErrorDetail(BaseModel):
    code: str
    message: str
    details: dict[str, Any] | None = None


class APIError(BaseModel):
    success: bool = False
    error: APIErrorDetail
