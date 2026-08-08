from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from app.db.base import Base, make_session_factory
from app.ops.heartbeat import HeartbeatRecorder, HeartbeatSnapshot, heartbeat_loop


@pytest.fixture
async def session_factory():
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = make_session_factory(engine)
    yield factory
    await engine.dispose()


async def test_record_and_latest_roundtrip(session_factory) -> None:
    recorder = HeartbeatRecorder(session_factory)
    snapshot = HeartbeatSnapshot(
        bot_id="test-bot", version="1.0.0", status="healthy", last_processed_event="tick-1"
    )
    await recorder.record(snapshot)

    latest = await recorder.latest("test-bot")
    assert latest is not None
    assert latest.bot_id == "test-bot"
    assert latest.status == "healthy"
    assert latest.last_processed_event == "tick-1"
    assert latest.process_id == snapshot.process_id


async def test_latest_returns_none_when_never_recorded(session_factory) -> None:
    recorder = HeartbeatRecorder(session_factory)
    assert await recorder.latest("never-seen") is None


async def test_retention_prunes_old_rows(session_factory) -> None:
    recorder = HeartbeatRecorder(session_factory, retention_max_rows=3)
    for i in range(6):
        await recorder.record(
            HeartbeatSnapshot(bot_id="prune-bot", version="1.0.0", status=f"tick-{i}")
        )

    from sqlalchemy import func, select

    from app.db.models import SystemHeartbeat

    async with session_factory() as session:
        result = await session.execute(
            select(func.count())
            .select_from(SystemHeartbeat)
            .where(SystemHeartbeat.bot_id == "prune-bot")
        )
        assert result.scalar_one() == 3

    latest = await recorder.latest("prune-bot")
    assert latest.status == "tick-5"


async def test_heartbeat_loop_records_on_every_tick(session_factory) -> None:
    recorder = HeartbeatRecorder(session_factory)
    ticks = 0
    sleeps: list[float] = []

    async def collect() -> HeartbeatSnapshot:
        nonlocal ticks
        ticks += 1
        if ticks >= 3:
            raise SystemExit("stop the loop for the test")
        return HeartbeatSnapshot(bot_id="loop-bot", version="1.0.0", status="healthy")

    async def sleep_fn(seconds: float) -> None:
        sleeps.append(seconds)

    with pytest.raises(SystemExit):
        await heartbeat_loop(recorder, collect, interval_seconds=5.0, sleep_fn=sleep_fn)

    assert ticks == 3
    assert sleeps == [5.0, 5.0]
    latest = await recorder.latest("loop-bot")
    assert latest is not None
