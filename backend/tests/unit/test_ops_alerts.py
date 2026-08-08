from __future__ import annotations

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine

from app.db.base import Base, make_session_factory
from app.ops.alerts import AlertService, AlertSeverity


@pytest.fixture
async def session_factory():
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = make_session_factory(engine)
    yield factory
    await engine.dispose()


async def test_emit_records_in_memory_and_persists(session_factory) -> None:
    svc = AlertService(session_factory=session_factory)
    await svc.emit(severity=AlertSeverity.WARNING, code="market_data_stale", message="BTC stale")

    recent = svc.recent()
    assert len(recent) == 1
    assert recent[0]["code"] == "market_data_stale"
    assert recent[0]["severity"] == "WARNING"

    from app.db.models import AlertEvent

    async with session_factory() as session:
        rows = (await session.execute(select(AlertEvent))).scalars().all()
    assert len(rows) == 1
    assert rows[0].code == "market_data_stale"
    assert rows[0].delivered_webhook is False


async def test_webhook_disabled_without_url(session_factory) -> None:
    svc = AlertService(session_factory=session_factory)
    assert svc.webhook_enabled is False


async def test_webhook_delivered_when_configured(session_factory) -> None:
    calls = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"ok": True})

    transport = httpx.MockTransport(handler)
    client = httpx.AsyncClient(transport=transport)

    svc = AlertService(
        session_factory=session_factory,
        webhook_url="https://example.test/webhook",
        webhook_provider="discord",
        http_client=client,
    )
    assert svc.webhook_enabled is True
    await svc.emit(severity=AlertSeverity.CRITICAL, code="watchdog_escalation", message="halted")

    assert len(calls) == 1
    await client.aclose()


async def test_webhook_failure_does_not_raise(session_factory) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    transport = httpx.MockTransport(handler)
    client = httpx.AsyncClient(transport=transport)

    svc = AlertService(
        session_factory=session_factory,
        webhook_url="https://example.test/webhook",
        webhook_provider="telegram",
        http_client=client,
    )
    # Must not raise even though the webhook delivery fails.
    await svc.emit(severity=AlertSeverity.CRITICAL, code="db_down", message="db unreachable")
    assert len(svc.recent()) == 1
    await client.aclose()


async def test_emit_never_raises_when_db_unavailable() -> None:
    def broken_factory():
        raise RuntimeError("db unreachable")

    svc = AlertService(session_factory=broken_factory)
    # Must not raise even though persistence is broken.
    await svc.emit(severity=AlertSeverity.INFO, code="test", message="test")
    assert len(svc.recent()) == 1
