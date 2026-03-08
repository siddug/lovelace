"""Tests for the system health monitor."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone, timedelta

import pytest

from lovelace.brain.health import SystemHealthMonitor, HealthReport


@pytest.mark.asyncio
async def test_entropy_all_success(db):
    """All-success tasks should have zero entropy."""
    from lovelace.db.models import tasks

    for i in range(5):
        await db.execute(tasks.insert().values(
            id=str(uuid.uuid4()), title=f"Task {i}", status="completed",
            trigger="manual", approval_mode="auto",
            budget_max_tokens=100000, tokens_used=100,
        ))

    monitor = SystemHealthMonitor(db)
    entropy = await monitor.compute_entropy(hours=24)
    assert entropy == 0.0


@pytest.mark.asyncio
async def test_entropy_mixed_outcomes(db):
    """Mixed outcomes should have positive entropy."""
    from lovelace.db.models import tasks

    for status in ["completed", "completed", "paused", "failed"]:
        await db.execute(tasks.insert().values(
            id=str(uuid.uuid4()), title="Task", status=status,
            trigger="manual", approval_mode="auto",
            budget_max_tokens=100000, tokens_used=100,
        ))

    monitor = SystemHealthMonitor(db)
    entropy = await monitor.compute_entropy(hours=24)
    assert entropy > 0.0
    assert entropy < 2.0  # max entropy for 3 categories is ~1.58


@pytest.mark.asyncio
async def test_defect_rate(db):
    """Defect rate should count failed + paused tasks."""
    from lovelace.db.models import tasks

    statuses = ["completed", "completed", "completed", "failed"]
    for s in statuses:
        await db.execute(tasks.insert().values(
            id=str(uuid.uuid4()), title="Task", status=s,
            trigger="manual", approval_mode="auto",
            budget_max_tokens=100000, tokens_used=100,
        ))

    monitor = SystemHealthMonitor(db)
    rate = await monitor.compute_defect_rate(hours=24)
    assert rate == 0.25  # 1 out of 4


@pytest.mark.asyncio
async def test_throughput(db):
    """Throughput should count completed tasks."""
    from lovelace.db.models import tasks

    now = datetime.now(timezone.utc)
    for i in range(3):
        await db.execute(tasks.insert().values(
            id=str(uuid.uuid4()), title=f"Task {i}", status="completed",
            trigger="manual", approval_mode="auto",
            budget_max_tokens=100000, tokens_used=500,
            completed_at=now,
        ))

    monitor = SystemHealthMonitor(db)
    tp = await monitor.compute_throughput(hours=24)
    assert tp["total_completed"] == 3
    assert tp["tokens_per_task"] == 500


@pytest.mark.asyncio
async def test_health_report(db):
    """Health report should return all metrics."""
    from lovelace.db.models import tasks

    for i in range(3):
        await db.execute(tasks.insert().values(
            id=str(uuid.uuid4()), title=f"Task {i}", status="completed",
            trigger="manual", approval_mode="auto",
            budget_max_tokens=100000, tokens_used=200,
            completed_at=datetime.now(timezone.utc),
        ))

    monitor = SystemHealthMonitor(db)
    report = await monitor.get_health_report(hours=24)

    assert isinstance(report, HealthReport)
    assert 0 <= report.overall_score <= 100
    assert report.entropy >= 0
    assert report.defect_rate >= 0
    assert report.computed_at is not None


@pytest.mark.asyncio
async def test_save_and_get_snapshots(db):
    """Should save and retrieve health snapshots."""
    monitor = SystemHealthMonitor(db)
    report = await monitor.get_health_report(hours=24)

    snap_id = await monitor.save_snapshot(report)
    assert snap_id

    snapshots = await monitor.get_recent_snapshots(limit=5)
    assert len(snapshots) == 1
    assert snapshots[0]["overall_score"] == report.overall_score


@pytest.mark.asyncio
async def test_rework_rate(db):
    """Tasks with multiple loop runs should count as rework."""
    from lovelace.db.models import budget_usage

    task_id = str(uuid.uuid4())
    # Two loop runs for same task
    for _ in range(2):
        await db.execute(budget_usage.insert().values(
            id=str(uuid.uuid4()), task_id=task_id,
            loop_id=str(uuid.uuid4()), tokens_used=100, model="test",
        ))

    # One loop run for another task
    await db.execute(budget_usage.insert().values(
        id=str(uuid.uuid4()), task_id=str(uuid.uuid4()),
        loop_id=str(uuid.uuid4()), tokens_used=50, model="test",
    ))

    monitor = SystemHealthMonitor(db)
    rate = await monitor.compute_rework_rate(hours=24)
    assert rate == 0.5  # 1 out of 2 tasks had rework
