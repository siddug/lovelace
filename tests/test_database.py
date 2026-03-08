"""Tests for the database layer."""

import pytest
from sqlalchemy import select


@pytest.mark.asyncio
async def test_db_create_tables(db):
    """All tables should exist after create_tables."""
    from lovelace.db.models import tasks, messages, heartbeat, budget_usage

    # Insert and query a task
    await db.execute(
        tasks.insert().values(
            id="test-1",
            title="Test task",
            status="pending",
            trigger="manual",
            approval_mode="auto",
            budget_max_tokens=10_000_000,
            tokens_used=0,
        )
    )
    row = await db.fetch_one(select(tasks).where(tasks.c.id == "test-1"))
    assert row is not None
    assert row["title"] == "Test task"
    assert row["status"] == "pending"
    assert row["budget_max_tokens"] == 10_000_000


@pytest.mark.asyncio
async def test_db_fetch_all(db):
    from lovelace.db.models import tasks

    await db.execute(
        tasks.insert().values(
            id="t1", title="Task 1", status="pending",
            trigger="manual", approval_mode="auto",
            budget_max_tokens=10_000_000, tokens_used=0,
        )
    )
    await db.execute(
        tasks.insert().values(
            id="t2", title="Task 2", status="completed",
            trigger="cron", approval_mode="auto",
            budget_max_tokens=10_000_000, tokens_used=500,
        )
    )
    rows = await db.fetch_all(select(tasks).order_by(tasks.c.id))
    assert len(rows) >= 2
    titles = [r["title"] for r in rows]
    assert "Task 1" in titles
    assert "Task 2" in titles


@pytest.mark.asyncio
async def test_db_fetch_one_missing(db):
    from lovelace.db.models import tasks

    row = await db.fetch_one(select(tasks).where(tasks.c.id == "nonexistent"))
    assert row is None


@pytest.mark.asyncio
async def test_db_messages(db):
    from lovelace.db.models import tasks, messages

    await db.execute(
        tasks.insert().values(
            id="msg-task", title="Msg task", status="pending",
            trigger="manual", approval_mode="auto",
            budget_max_tokens=10_000_000, tokens_used=0,
        )
    )
    await db.execute(
        messages.insert().values(
            id="m1", task_id="msg-task", role="user", content="hello"
        )
    )
    await db.execute(
        messages.insert().values(
            id="m2", task_id="msg-task", role="assistant", content="hi there"
        )
    )
    rows = await db.fetch_all(
        select(messages).where(messages.c.task_id == "msg-task").order_by(messages.c.id)
    )
    assert len(rows) == 2
    assert rows[0]["role"] == "user"
    assert rows[1]["content"] == "hi there"
