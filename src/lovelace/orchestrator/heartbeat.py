"""Heartbeat manager — tracks liveness and handles graceful shutdown."""

from __future__ import annotations

import asyncio
import logging
import os
import signal
from datetime import datetime, timezone
from typing import Callable, TYPE_CHECKING

if TYPE_CHECKING:
    from lovelace.db.database import Database

logger = logging.getLogger(__name__)


class HeartbeatManager:
    def __init__(self, db: Database, interval_seconds: int = 30):
        self._db = db
        self._interval = interval_seconds
        self._running = False
        self._task: asyncio.Task | None = None
        self._shutdown_callbacks: list[Callable] = []

    def on_shutdown(self, callback: Callable) -> None:
        self._shutdown_callbacks.append(callback)

    async def start(self) -> None:
        self._running = True
        await self._write_heartbeat("alive")

        # Register signal handlers
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, lambda s=sig: asyncio.create_task(self._handle_signal(s)))

        self._task = asyncio.create_task(self._heartbeat_loop())
        logger.info("Heartbeat started")

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        await self._write_heartbeat("stopped")
        logger.info("Heartbeat stopped")

    async def _heartbeat_loop(self) -> None:
        while self._running:
            try:
                await self._write_heartbeat("alive")
                await asyncio.sleep(self._interval)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Heartbeat error: {e}")
                await asyncio.sleep(5)

    async def _write_heartbeat(self, status: str) -> None:
        from lovelace.db.models import heartbeat

        now = datetime.now(timezone.utc)
        pid = os.getpid()

        # Upsert — try update first, then insert
        result = await self._db.execute(
            heartbeat.update().where(heartbeat.c.id == 1).values(
                last_beat=now, pid=pid, status=status
            )
        )
        if result.rowcount == 0:
            await self._db.execute(
                heartbeat.insert().values(id=1, last_beat=now, pid=pid, status=status)
            )

    async def check_orphaned(self) -> bool:
        """Check if there's a stale heartbeat from a previous run."""
        from lovelace.db.models import heartbeat
        from sqlalchemy import select

        row = await self._db.fetch_one(select(heartbeat).where(heartbeat.c.id == 1))
        if not row:
            return False

        if row["status"] == "alive":
            # Check if the PID is still running
            old_pid = row.get("pid")
            if old_pid:
                try:
                    os.kill(old_pid, 0)
                    return True  # Process still alive — another instance running
                except OSError:
                    pass  # Process dead — orphaned
            return True  # Has alive status but can't verify — assume orphaned

        return False

    async def _handle_signal(self, sig: signal.Signals) -> None:
        logger.info(f"Received signal {sig.name}, shutting down gracefully...")
        self._running = False
        for callback in self._shutdown_callbacks:
            try:
                result = callback()
                if asyncio.iscoroutine(result):
                    await result
            except Exception as e:
                logger.error(f"Shutdown callback error: {e}")
        await self.stop()
