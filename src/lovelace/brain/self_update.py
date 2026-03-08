"""Self-update manager — auto-deploy agent improvements with canary + rollback."""

from __future__ import annotations

import difflib
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from sqlalchemy import select, func

if TYPE_CHECKING:
    from lovelace.db.database import Database
    from lovelace.orchestrator.events import EventBus

logger = logging.getLogger(__name__)

CANARY_WINDOW = 3  # number of runs to monitor after deploy
BUDGET_SPIKE_THRESHOLD = 3.0  # rollback if burn rate exceeds 3x baseline


@dataclass
class UpdateResult:
    version: int
    status: str  # "deployed", "failed"
    diff: str
    description: str


class SelfUpdateManager:
    """Agent auto-deploys its own improvements. No user approval gate.

    Flow:
    1. Agent writes improved code → deployed immediately
    2. Diff posted via event bus (dashboard notification)
    3. Orchestrator monitors next 3 runs as canary window
    4. If crash/circuit-break/budget spike → auto-rollback
    5. All versions + diffs stored in DB for audit trail
    """

    def __init__(
        self,
        db: Database,
        event_bus: EventBus | None = None,
        versions_dir: Path | None = None,
    ):
        self._db = db
        self._event_bus = event_bus
        self._versions_dir = versions_dir or Path.home() / ".lovelace" / "versions"

    async def get_current_version(self) -> int:
        """Get the current active version number."""
        from lovelace.db.models import agent_versions

        result = await self._db.fetch_one(
            select(func.max(agent_versions.c.version).label("max_v"))
            .where(agent_versions.c.status == "active")
        )
        return (result.get("max_v") or 0) if result else 0

    async def _get_max_version(self) -> int:
        """Get the highest version number (any status)."""
        from lovelace.db.models import agent_versions

        result = await self._db.fetch_one(
            select(func.max(agent_versions.c.version).label("max_v"))
        )
        return (result.get("max_v") or 0) if result else 0

    async def deploy_update(
        self,
        new_code: str,
        description: str,
        file_path: str = "agent_loop.py",
    ) -> UpdateResult:
        """Deploy a new version of agent code.

        1. Save current version as rollback target
        2. Write new version to versions/vN+1/
        3. Report diff via event bus
        """
        from lovelace.db.models import agent_versions

        current_version = await self._get_max_version()
        new_version = current_version + 1

        # Read current code for diff
        current_dir = self._versions_dir / f"v{current_version}"
        current_file = current_dir / file_path
        old_code = ""
        if current_file.exists():
            old_code = current_file.read_text()

        # Compute diff
        diff = "\n".join(difflib.unified_diff(
            old_code.splitlines(),
            new_code.splitlines(),
            fromfile=f"v{current_version}/{file_path}",
            tofile=f"v{new_version}/{file_path}",
            lineterm="",
        ))

        # Write new version
        new_dir = self._versions_dir / f"v{new_version}"
        new_dir.mkdir(parents=True, exist_ok=True)
        (new_dir / file_path).write_text(new_code)

        # Save to DB with canary status
        version_id = str(uuid.uuid4())
        await self._db.execute(
            agent_versions.insert().values(
                id=version_id,
                version=new_version,
                description=description,
                diff=diff,
                status="canary",
                canary_runs=0,
                canary_failures=0,
            )
        )

        # Emit event
        if self._event_bus:
            await self._event_bus.emit("agent.updated", {
                "version": new_version,
                "description": description,
                "diff_lines": len(diff.splitlines()),
            })

        logger.info(f"Deployed agent v{new_version}: {description}")
        return UpdateResult(
            version=new_version,
            status="deployed",
            diff=diff,
            description=description,
        )

    async def record_canary_run(self, success: bool) -> str | None:
        """Record a run result during the canary window.

        Returns rollback reason if auto-rollback is triggered, None otherwise.
        """
        from lovelace.db.models import agent_versions

        # Find the current canary version
        canary = await self._db.fetch_one(
            select(agent_versions)
            .where(agent_versions.c.status == "canary")
            .order_by(agent_versions.c.version.desc())
            .limit(1)
        )
        if not canary:
            return None

        new_runs = canary["canary_runs"] + 1
        new_failures = canary["canary_failures"] + (0 if success else 1)

        await self._db.execute(
            agent_versions.update()
            .where(agent_versions.c.id == canary["id"])
            .values(canary_runs=new_runs, canary_failures=new_failures)
        )

        # Check if we should rollback
        if not success:
            reason = f"Canary failure on run {new_runs}"
            await self.rollback(canary["version"], reason)
            return reason

        # Check if canary window is complete
        if new_runs >= CANARY_WINDOW:
            # Promote to active
            await self._db.execute(
                agent_versions.update()
                .where(agent_versions.c.id == canary["id"])
                .values(status="active")
            )
            if self._event_bus:
                await self._event_bus.emit("agent.canary_passed", {
                    "version": canary["version"],
                    "runs": new_runs,
                })
            logger.info(f"Agent v{canary['version']} promoted to active after {new_runs} successful runs")

        return None

    async def check_budget_spike(self, current_burn_rate: float) -> str | None:
        """Check if budget burn rate has spiked vs baseline. Returns rollback reason or None."""
        from lovelace.db.models import agent_versions, health_snapshots

        canary = await self._db.fetch_one(
            select(agent_versions)
            .where(agent_versions.c.status == "canary")
            .order_by(agent_versions.c.version.desc())
            .limit(1)
        )
        if not canary:
            return None

        # Get baseline burn rate from recent health snapshots
        baseline = await self._db.fetch_one(
            select(func.avg(health_snapshots.c.budget_burn_rate).label("avg_rate"))
            .where(health_snapshots.c.budget_burn_rate.isnot(None))
        )
        baseline_rate = (baseline.get("avg_rate") or 0) if baseline else 0

        if baseline_rate > 0 and current_burn_rate > baseline_rate * BUDGET_SPIKE_THRESHOLD:
            reason = (
                f"Budget burn rate spike: {current_burn_rate:.0f} tokens/hr "
                f"vs baseline {baseline_rate:.0f} (>{BUDGET_SPIKE_THRESHOLD}x)"
            )
            await self.rollback(canary["version"], reason)
            return reason

        return None

    async def rollback(self, version: int, reason: str) -> None:
        """Rollback a version — mark as rolled_back and notify."""
        from lovelace.db.models import agent_versions

        await self._db.execute(
            agent_versions.update()
            .where(agent_versions.c.version == version)
            .values(
                status="rolled_back",
                rolled_back_at=datetime.now(timezone.utc),
                rollback_reason=reason,
            )
        )

        if self._event_bus:
            await self._event_bus.emit("agent.rolled_back", {
                "version": version,
                "reason": reason,
            })

        logger.warning(f"Rolled back agent v{version}: {reason}")

    async def list_versions(self, limit: int = 20) -> list[dict]:
        """List agent versions."""
        from lovelace.db.models import agent_versions

        return await self._db.fetch_all(
            select(agent_versions)
            .order_by(agent_versions.c.version.desc())
            .limit(limit)
        )
