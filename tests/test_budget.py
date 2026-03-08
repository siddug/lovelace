"""Tests for the budget management service."""

import pytest

from lovelace.orchestrator.budget import BudgetManager, BudgetStatus


@pytest.mark.asyncio
async def test_budget_initial_remaining(db):
    """Fresh task should have full budget available."""
    from lovelace.db.models import tasks

    await db.execute(
        tasks.insert().values(
            id="budget-t1", title="Budget test", status="pending",
            trigger="manual", approval_mode="auto",
            budget_max_tokens=10_000_000, tokens_used=0,
        )
    )
    mgr = BudgetManager(db, default_per_loop=100_000, default_per_task=10_000_000)
    remaining = await mgr.remaining_for_loop("budget-t1", "loop-1")
    assert remaining == 100_000  # min(per_loop, per_task)


@pytest.mark.asyncio
async def test_budget_record_and_check(db):
    """Recording usage should decrease remaining budget."""
    from lovelace.db.models import tasks

    await db.execute(
        tasks.insert().values(
            id="budget-t2", title="Budget test 2", status="pending",
            trigger="manual", approval_mode="auto",
            budget_max_tokens=10_000_000, tokens_used=0,
        )
    )
    mgr = BudgetManager(db, default_per_loop=100_000, default_per_task=10_000_000)

    await mgr.record_usage("budget-t2", "loop-1", 50_000, "mistral-large-latest")
    remaining = await mgr.remaining_for_loop("budget-t2", "loop-1")
    assert remaining == 50_000


@pytest.mark.asyncio
async def test_budget_exhausted(db):
    """Budget should be exhausted when usage exceeds limit."""
    from lovelace.db.models import tasks

    await db.execute(
        tasks.insert().values(
            id="budget-t3", title="Budget test 3", status="pending",
            trigger="manual", approval_mode="auto",
            budget_max_tokens=10_000_000, tokens_used=0,
        )
    )
    mgr = BudgetManager(db, default_per_loop=1000, default_per_task=10_000_000)

    await mgr.record_usage("budget-t3", "loop-1", 1000, "mistral-large-latest")
    report = await mgr.check_budget("budget-t3", "loop-1")
    assert report.loop_status == BudgetStatus.EXHAUSTED


@pytest.mark.asyncio
async def test_budget_warn_at_80_percent(db):
    from lovelace.db.models import tasks

    await db.execute(
        tasks.insert().values(
            id="budget-t4", title="Budget test 4", status="pending",
            trigger="manual", approval_mode="auto",
            budget_max_tokens=10_000_000, tokens_used=0,
        )
    )
    mgr = BudgetManager(db, default_per_loop=1000, default_per_task=10_000_000)

    await mgr.record_usage("budget-t4", "loop-1", 850, "mistral-large-latest")
    report = await mgr.check_budget("budget-t4", "loop-1")
    assert report.loop_status == BudgetStatus.WARN


@pytest.mark.asyncio
async def test_budget_task_level_tracking(db):
    """Task-level budget should track across multiple loops."""
    from lovelace.db.models import tasks

    await db.execute(
        tasks.insert().values(
            id="budget-t5", title="Budget test 5", status="pending",
            trigger="manual", approval_mode="auto",
            budget_max_tokens=5000, tokens_used=0,
        )
    )
    mgr = BudgetManager(db, default_per_loop=100_000, default_per_task=5000)

    await mgr.record_usage("budget-t5", "loop-1", 2000, "mistral-large-latest")
    await mgr.record_usage("budget-t5", "loop-2", 2000, "mistral-large-latest")

    report = await mgr.check_budget("budget-t5", "loop-3")
    assert report.tokens_used_task == 4000
    assert report.task_status == BudgetStatus.WARN  # 4000/5000 = 80%
