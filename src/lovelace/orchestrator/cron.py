"""Cron manager — scheduled task execution with chain scheduling + failsafe poller."""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Awaitable, TYPE_CHECKING

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

if TYPE_CHECKING:
    from lovelace.db.database import Database
    from lovelace.orchestrator.events import EventBus

logger = logging.getLogger(__name__)


class CronManager:
    """Manages scheduled tasks using APScheduler.

    Uses two strategies (BTW pattern):
    1. Chain scheduling: after each run completes, schedule the next
    2. Failsafe poller: every 60s, check for missed runs
    """

    def __init__(
        self,
        db: Database,
        event_bus: EventBus,
        on_trigger: Callable[[str, dict], Awaitable[None]],
    ):
        self._db = db
        self._event_bus = event_bus
        self._on_trigger = on_trigger  # callback: (cron_id, task_template) -> None
        self._scheduler = AsyncIOScheduler()
        self._poller_task: asyncio.Task | None = None

    async def start(self) -> None:
        """Start the scheduler and failsafe poller."""
        self._scheduler.start()

        # Load existing cron jobs from DB
        await self._load_jobs()

        # Start failsafe poller
        self._poller_task = asyncio.create_task(self._failsafe_poller())
        logger.info("Cron manager started")

    async def stop(self) -> None:
        """Stop the scheduler and poller."""
        if self._poller_task:
            self._poller_task.cancel()
            try:
                await self._poller_task
            except asyncio.CancelledError:
                pass
        self._scheduler.shutdown(wait=False)
        logger.info("Cron manager stopped")

    async def add_job(
        self,
        expression: str,
        task_template: dict,
        timezone_str: str = "UTC",
        approval_mode: str = "auto",
    ) -> str:
        """Add a new cron job. Returns job ID."""
        from lovelace.db.models import cron_jobs

        job_id = str(uuid.uuid4())
        trigger = CronTrigger.from_crontab(expression, timezone=timezone_str)
        next_run = trigger.get_next_fire_time(None, datetime.now(timezone.utc))

        await self._db.execute(
            cron_jobs.insert().values(
                id=job_id,
                expression=expression,
                timezone=timezone_str,
                task_template=task_template,
                enabled=True,
                next_run=next_run,
                approval_mode=approval_mode,
            )
        )

        # Schedule in APScheduler
        self._scheduler.add_job(
            self._execute_job,
            trigger=trigger,
            id=job_id,
            args=[job_id],
            replace_existing=True,
        )

        await self._event_bus.emit("cron.added", {"job_id": job_id, "expression": expression})
        logger.info(f"Added cron job {job_id}: {expression}")
        return job_id

    async def remove_job(self, job_id: str) -> None:
        """Remove a cron job."""
        from lovelace.db.models import cron_jobs

        await self._db.execute(
            cron_jobs.update().where(cron_jobs.c.id == job_id).values(enabled=False)
        )
        try:
            self._scheduler.remove_job(job_id)
        except Exception:
            pass
        await self._event_bus.emit("cron.removed", {"job_id": job_id})

    async def list_jobs(self) -> list[dict]:
        """List all cron jobs."""
        from lovelace.db.models import cron_jobs
        from sqlalchemy import select

        return await self._db.fetch_all(
            select(cron_jobs).order_by(cron_jobs.c.created_at.desc())
        )

    async def _execute_job(self, job_id: str) -> None:
        """Execute a cron job — create a task from the template."""
        from lovelace.db.models import cron_jobs
        from sqlalchemy import select

        job = await self._db.fetch_one(
            select(cron_jobs).where(cron_jobs.c.id == job_id)
        )
        if not job or not job["enabled"]:
            return

        logger.info(f"Executing cron job {job_id}")
        await self._event_bus.emit("cron.triggered", {"job_id": job_id})

        try:
            await self._on_trigger(job_id, job["task_template"])
        except Exception as e:
            logger.error(f"Cron job {job_id} failed: {e}")
            await self._event_bus.emit("cron.error", {"job_id": job_id, "error": str(e)})

        # Update last_run and compute next_run (chain scheduling)
        now = datetime.now(timezone.utc)
        trigger = CronTrigger.from_crontab(job["expression"], timezone=job["timezone"])
        next_run = trigger.get_next_fire_time(None, now)

        await self._db.execute(
            cron_jobs.update().where(cron_jobs.c.id == job_id).values(
                last_run=now,
                next_run=next_run,
            )
        )

    async def _load_jobs(self) -> None:
        """Load enabled cron jobs from DB into the scheduler."""
        from lovelace.db.models import cron_jobs
        from sqlalchemy import select

        jobs = await self._db.fetch_all(
            select(cron_jobs).where(cron_jobs.c.enabled == True)
        )
        for job in jobs:
            try:
                trigger = CronTrigger.from_crontab(
                    job["expression"], timezone=job["timezone"]
                )
                self._scheduler.add_job(
                    self._execute_job,
                    trigger=trigger,
                    id=job["id"],
                    args=[job["id"]],
                    replace_existing=True,
                )
                logger.info(f"Loaded cron job {job['id']}: {job['expression']}")
            except Exception as e:
                logger.error(f"Failed to load cron job {job['id']}: {e}")

    async def _failsafe_poller(self) -> None:
        """Every 60s, check for missed cron runs (failsafe)."""
        while True:
            try:
                await asyncio.sleep(60)
                await self._check_missed_runs()
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Failsafe poller error: {e}")

    async def _check_missed_runs(self) -> None:
        """Find cron jobs whose next_run is in the past and execute them."""
        from lovelace.db.models import cron_jobs
        from sqlalchemy import select

        now = datetime.now(timezone.utc)
        missed = await self._db.fetch_all(
            select(cron_jobs).where(
                cron_jobs.c.enabled == True,
                cron_jobs.c.next_run < now,
            )
        )
        for job in missed:
            logger.warning(f"Missed cron run detected for job {job['id']}, executing now")
            await self._event_bus.emit("cron.missed", {"job_id": job["id"]})
            await self._execute_job(job["id"])
