"""Tests for the trace logger."""

import pytest
from sqlalchemy import select

from lovelace.traces.logger import TraceLogger


@pytest.mark.asyncio
async def test_log_turn(db):
    logger = TraceLogger(db)
    trace_id = await logger.log_turn(
        task_id="trace-task-1",
        loop_id="loop-1",
        turn_number=1,
        tool_calls=[{"name": "shell_exec", "arguments": '{"command": "ls"}'}],
        tokens_used=500,
        duration_ms=1200,
    )
    assert trace_id

    from lovelace.db.models import traces
    row = await db.fetch_one(select(traces).where(traces.c.id == trace_id))
    assert row is not None
    assert row["task_id"] == "trace-task-1"
    assert row["tokens_used"] == 500
    assert row["duration_ms"] == 1200


@pytest.mark.asyncio
async def test_log_event(db):
    logger = TraceLogger(db)
    event_id = await logger.log_event("task.created", {"task_id": "t1"})
    assert event_id

    from lovelace.db.models import events
    row = await db.fetch_one(select(events).where(events.c.id == event_id))
    assert row is not None
    assert row["event_type"] == "task.created"


@pytest.mark.asyncio
async def test_log_metric(db):
    logger = TraceLogger(db)
    metric_id = await logger.log_metric("tokens_used", 1500.0, {"model": "mistral-large"})
    assert metric_id

    from lovelace.db.models import metrics
    row = await db.fetch_one(select(metrics).where(metrics.c.id == metric_id))
    assert row is not None
    assert row["name"] == "tokens_used"
    assert row["value"] == 1500.0
