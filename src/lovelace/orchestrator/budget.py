"""Budget management service — enforces token limits."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

from sqlalchemy import select, func

if TYPE_CHECKING:
    from lovelace.db.database import Database


class BudgetStatus(Enum):
    PROCEED = "proceed"
    WARN = "warn"  # >80% used
    EXHAUSTED = "exhausted"


@dataclass
class BudgetReport:
    task_id: str
    loop_id: str | None
    tokens_used_loop: int
    tokens_used_task: int
    max_tokens_loop: int
    max_tokens_task: int
    loop_status: BudgetStatus
    task_status: BudgetStatus


class BudgetManager:
    """Runs in the orchestrator — the brain cannot bypass it."""

    def __init__(self, db: Database, default_per_loop: int = 100_000, default_per_task: int = 10_000_000):
        self._db = db
        self.default_per_loop = default_per_loop
        self.default_per_task = default_per_task

    async def get_task_usage(self, task_id: str) -> int:
        from lovelace.db.models import budget_usage

        result = await self._db.fetch_one(
            select(func.sum(budget_usage.c.tokens_used).label("total")).where(
                budget_usage.c.task_id == task_id
            )
        )
        return (result.get("total") or 0) if result else 0

    async def get_loop_usage(self, task_id: str, loop_id: str) -> int:
        from lovelace.db.models import budget_usage

        result = await self._db.fetch_one(
            select(func.sum(budget_usage.c.tokens_used).label("total")).where(
                budget_usage.c.task_id == task_id,
                budget_usage.c.loop_id == loop_id,
            )
        )
        return (result.get("total") or 0) if result else 0

    async def get_task_limit(self, task_id: str) -> tuple[int, int]:
        """Returns (per_loop_limit, per_task_limit) for a task."""
        from lovelace.db.models import budget_limits

        # Check task-specific limit first
        row = await self._db.fetch_one(
            select(budget_limits).where(budget_limits.c.task_id == task_id)
        )
        if row:
            return row["max_tokens_per_loop"], row["max_tokens_per_task"]

        # Fall back to global default
        row = await self._db.fetch_one(
            select(budget_limits).where(budget_limits.c.task_id.is_(None))
        )
        if row:
            return row["max_tokens_per_loop"], row["max_tokens_per_task"]

        return self.default_per_loop, self.default_per_task

    def _status(self, used: int, limit: int) -> BudgetStatus:
        if used >= limit:
            return BudgetStatus.EXHAUSTED
        if used >= limit * 0.8:
            return BudgetStatus.WARN
        return BudgetStatus.PROCEED

    async def check_budget(self, task_id: str, loop_id: str) -> BudgetReport:
        per_loop, per_task = await self.get_task_limit(task_id)
        loop_used = await self.get_loop_usage(task_id, loop_id)
        task_used = await self.get_task_usage(task_id)

        return BudgetReport(
            task_id=task_id,
            loop_id=loop_id,
            tokens_used_loop=loop_used,
            tokens_used_task=task_used,
            max_tokens_loop=per_loop,
            max_tokens_task=per_task,
            loop_status=self._status(loop_used, per_loop),
            task_status=self._status(task_used, per_task),
        )

    async def record_usage(self, task_id: str, loop_id: str, tokens: int, model: str) -> None:
        from lovelace.db.models import budget_usage, tasks

        await self._db.execute(
            budget_usage.insert().values(
                id=str(uuid.uuid4()),
                task_id=task_id,
                loop_id=loop_id,
                tokens_used=tokens,
                model=model,
            )
        )
        # Also update the running total on the task
        await self._db.execute(
            tasks.update().where(tasks.c.id == task_id).values(
                tokens_used=tasks.c.tokens_used + tokens
            )
        )

    async def remaining_for_loop(self, task_id: str, loop_id: str) -> int:
        per_loop, per_task = await self.get_task_limit(task_id)
        loop_used = await self.get_loop_usage(task_id, loop_id)
        task_used = await self.get_task_usage(task_id)
        return min(per_loop - loop_used, per_task - task_used)
