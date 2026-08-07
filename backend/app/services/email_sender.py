"""Email-sending port for verification/reset flows.

Real delivery (SMTP/SES/etc.) is a Notification Service concern
(`ROADMAP.md` Phase 15). This phase only needs the architecture: a stable
interface the Auth Service depends on, with a dev-safe default adapter that
never sends real email. Swapping in a production adapter later requires no
caller changes — same pattern as `IExchangeAdapter` (ARCHITECTURE.md §5).
"""

from __future__ import annotations

from typing import Protocol

from app.core.logging import get_logger

logger = get_logger(__name__)


class EmailSender(Protocol):
    async def send_verification_email(self, *, to_email: str, token: str) -> None: ...

    async def send_password_reset_email(self, *, to_email: str, token: str) -> None: ...


class ConsoleEmailSender:
    """Dev-only adapter: logs the email instead of sending it."""

    async def send_verification_email(self, *, to_email: str, token: str) -> None:
        logger.info("email_verification_dispatch", to=to_email, token=token)

    async def send_password_reset_email(self, *, to_email: str, token: str) -> None:
        logger.info("password_reset_dispatch", to=to_email, token=token)
