"""Tests for the memory manager."""

from __future__ import annotations

import pytest

from lovelace.brain.memory import MemoryManager


@pytest.mark.asyncio
async def test_long_term_memory_crud(db):
    """Store and retrieve long-term memory, with versioning."""
    mm = MemoryManager(db)

    # Initially empty
    content = await mm.get_long_term()
    assert content == ""

    # Write v1
    v1 = await mm.update_long_term("User prefers Python 3.12")
    assert v1 == 1
    assert await mm.get_long_term() == "User prefers Python 3.12"

    # Write v2
    v2 = await mm.update_long_term("User prefers Python 3.12. Uses Mistral.")
    assert v2 == 2
    assert await mm.get_long_term() == "User prefers Python 3.12. Uses Mistral."

    # Retrieve specific version
    assert await mm.get_long_term_version(1) == "User prefers Python 3.12"
    assert await mm.get_long_term_version(99) is None


@pytest.mark.asyncio
async def test_episodic_memory_save_and_search(db):
    """Save episodic memories and search by keyword."""
    mm = MemoryManager(db)

    await mm.save_episode("task-1", "Fixed a bug in the login form")
    await mm.save_episode("task-2", "Deployed new API endpoints for users")
    await mm.save_episode("task-3", "Fixed CSS layout bug on dashboard")

    # Search
    results = await mm.search_episodic("bug")
    assert len(results) == 2
    summaries = [r["summary"] for r in results]
    assert any("login" in s for s in summaries)
    assert any("CSS" in s for s in summaries)


@pytest.mark.asyncio
async def test_episodic_recent(db):
    """Get recent episodes in reverse chronological order."""
    mm = MemoryManager(db)

    await mm.save_episode("task-1", "First task")
    await mm.save_episode("task-2", "Second task")

    recent = await mm.get_recent_episodes(limit=5)
    assert len(recent) == 2
    summaries = {r["summary"] for r in recent}
    assert summaries == {"First task", "Second task"}


@pytest.mark.asyncio
async def test_summarize_task(db):
    """Summarize a task from its messages."""
    from lovelace.db.models import tasks, messages
    import uuid

    task_id = str(uuid.uuid4())
    await db.execute(
        tasks.insert().values(
            id=task_id, title="Fix login", status="completed",
            trigger="manual", approval_mode="auto",
            budget_max_tokens=100000, tokens_used=500,
        )
    )
    await db.execute(
        messages.insert().values(
            id=str(uuid.uuid4()), task_id=task_id,
            role="user", content="Please fix the login bug",
        )
    )
    await db.execute(
        messages.insert().values(
            id=str(uuid.uuid4()), task_id=task_id,
            role="assistant", content="I fixed the login bug by updating the auth handler.",
        )
    )

    mm = MemoryManager(db)
    summary = await mm.summarize_task(task_id)

    assert "Fix login" in summary
    assert "fix the login bug" in summary
    assert "auth handler" in summary
