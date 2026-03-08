"""Tests for the heartbeat manager."""

import pytest
from sqlalchemy import select

from lovelace.orchestrator.heartbeat import HeartbeatManager


@pytest.mark.asyncio
async def test_heartbeat_write(db):
    hb = HeartbeatManager(db, interval_seconds=999)  # long interval, won't loop
    await hb._write_heartbeat("alive")

    from lovelace.db.models import heartbeat
    row = await db.fetch_one(select(heartbeat).where(heartbeat.c.id == 1))
    assert row is not None
    assert row["status"] == "alive"
    assert row["pid"] is not None


@pytest.mark.asyncio
async def test_heartbeat_update(db):
    hb = HeartbeatManager(db, interval_seconds=999)
    await hb._write_heartbeat("alive")
    await hb._write_heartbeat("stopped")

    from lovelace.db.models import heartbeat
    row = await db.fetch_one(select(heartbeat).where(heartbeat.c.id == 1))
    assert row["status"] == "stopped"


@pytest.mark.asyncio
async def test_heartbeat_check_orphaned_no_record(db):
    hb = HeartbeatManager(db, interval_seconds=999)
    assert not await hb.check_orphaned()
