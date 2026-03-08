"""System health monitor — entropy and industrial engineering metrics."""

from __future__ import annotations

import math
import uuid
import logging
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from typing import TYPE_CHECKING

from sqlalchemy import select, func

if TYPE_CHECKING:
    from lovelace.db.database import Database

logger = logging.getLogger(__name__)


@dataclass
class HealthReport:
    entropy: float
    throughput_tasks_per_hour: float
    avg_cycle_time_seconds: float
    defect_rate: float
    utilization: float
    rework_rate: float
    budget_burn_rate: float
    drift_score: float
    overall_score: float
    computed_at: datetime


class SystemHealthMonitor:
    """Industrial-engineering-inspired metrics for system health."""

    def __init__(self, db: Database):
        self._db = db

    async def compute_entropy(self, hours: int = 24) -> float:
        """Shannon entropy of task outcomes.

        Low entropy = system is consistent (most tasks succeed or most fail).
        High entropy = unpredictable (mixed outcomes).
        """
        from lovelace.db.models import tasks

        cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
        rows = await self._db.fetch_all(
            select(tasks.c.status)
            .where(tasks.c.updated_at >= cutoff)
            .where(tasks.c.status.in_(["completed", "paused", "failed"]))
        )
        if not rows:
            return 0.0

        counts = Counter(r["status"] for r in rows)
        total = sum(counts.values())
        if total == 0:
            return 0.0

        entropy = 0.0
        for count in counts.values():
            p = count / total
            if p > 0:
                entropy -= p * math.log2(p)
        return round(entropy, 4)

    async def compute_throughput(self, hours: int = 24) -> dict:
        """Tasks completed per hour and tokens per task."""
        from lovelace.db.models import tasks

        cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
        rows = await self._db.fetch_all(
            select(tasks.c.tokens_used, tasks.c.completed_at)
            .where(tasks.c.status == "completed")
            .where(tasks.c.completed_at >= cutoff)
        )
        completed = len(rows)
        tasks_per_hour = completed / max(hours, 1)
        tokens_total = sum(r["tokens_used"] or 0 for r in rows)
        tokens_per_task = tokens_total / max(completed, 1)

        return {
            "tasks_per_hour": round(tasks_per_hour, 2),
            "tokens_per_task": round(tokens_per_task, 0),
            "total_completed": completed,
        }

    async def compute_cycle_time(self, hours: int = 24) -> dict:
        """Average time from task creation to completion."""
        from lovelace.db.models import tasks

        cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
        rows = await self._db.fetch_all(
            select(tasks.c.created_at, tasks.c.completed_at)
            .where(tasks.c.status == "completed")
            .where(tasks.c.completed_at >= cutoff)
            .where(tasks.c.completed_at.isnot(None))
        )
        if not rows:
            return {"avg_seconds": 0.0, "min_seconds": 0.0, "max_seconds": 0.0}

        durations = []
        for r in rows:
            if r["created_at"] and r["completed_at"]:
                delta = r["completed_at"] - r["created_at"]
                durations.append(delta.total_seconds())

        if not durations:
            return {"avg_seconds": 0.0, "min_seconds": 0.0, "max_seconds": 0.0}

        return {
            "avg_seconds": round(sum(durations) / len(durations), 1),
            "min_seconds": round(min(durations), 1),
            "max_seconds": round(max(durations), 1),
        }

    async def compute_defect_rate(self, hours: int = 24) -> float:
        """Percentage of tasks that failed or required circuit-break."""
        from lovelace.db.models import tasks

        cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
        all_rows = await self._db.fetch_all(
            select(tasks.c.status)
            .where(tasks.c.updated_at >= cutoff)
            .where(tasks.c.status.in_(["completed", "paused", "failed"]))
        )
        if not all_rows:
            return 0.0

        total = len(all_rows)
        defects = sum(1 for r in all_rows if r["status"] in ("failed", "paused"))
        return round(defects / total, 4)

    async def compute_utilization(self, hours: int = 24) -> float:
        """Ratio of active processing time vs total time window."""
        from lovelace.db.models import traces

        cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
        result = await self._db.fetch_one(
            select(func.sum(traces.c.duration_ms).label("total_ms"))
            .where(traces.c.created_at >= cutoff)
        )
        total_ms = (result["total_ms"] or 0) if result else 0
        window_ms = hours * 3600 * 1000
        return round(min(total_ms / max(window_ms, 1), 1.0), 4)

    async def compute_rework_rate(self, hours: int = 24) -> float:
        """How often tasks get multiple run invocations (re-runs)."""
        from lovelace.db.models import budget_usage

        cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
        rows = await self._db.fetch_all(
            select(
                budget_usage.c.task_id,
                func.count().label("loop_count"),
            )
            .where(budget_usage.c.created_at >= cutoff)
            .group_by(budget_usage.c.task_id)
        )
        if not rows:
            return 0.0

        multi_run = sum(1 for r in rows if r["loop_count"] > 1)
        return round(multi_run / len(rows), 4)

    async def compute_budget_burn_rate(self, hours: int = 24) -> dict:
        """Token spend velocity — current rate vs recent average."""
        from lovelace.db.models import budget_usage

        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(hours=hours)

        result = await self._db.fetch_one(
            select(func.sum(budget_usage.c.tokens_used).label("total"))
            .where(budget_usage.c.created_at >= cutoff)
        )
        recent_tokens = (result["total"] or 0) if result else 0
        tokens_per_hour = recent_tokens / max(hours, 1)

        return {
            "tokens_per_hour": round(tokens_per_hour, 0),
            "tokens_in_window": recent_tokens,
        }

    async def compute_drift_score(self, hours: int = 24) -> float:
        """Behavioral divergence: compares recent tool-call distribution
        against the overall baseline. Uses Jensen-Shannon divergence."""
        from lovelace.db.models import traces

        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(hours=hours)

        # Baseline: all-time tool call distribution
        all_rows = await self._db.fetch_all(
            select(traces.c.tool_calls)
            .where(traces.c.tool_calls.isnot(None))
        )
        # Recent: last N hours
        recent_rows = await self._db.fetch_all(
            select(traces.c.tool_calls)
            .where(traces.c.tool_calls.isnot(None))
            .where(traces.c.created_at >= cutoff)
        )

        if not all_rows or not recent_rows:
            return 0.0

        def extract_tool_names(rows):
            names = Counter()
            for r in rows:
                calls = r["tool_calls"]
                if isinstance(calls, list):
                    for tc in calls:
                        if isinstance(tc, dict):
                            names[tc.get("name", "?")] += 1
            return names

        baseline = extract_tool_names(all_rows)
        recent = extract_tool_names(recent_rows)

        if not baseline or not recent:
            return 0.0

        # Jensen-Shannon divergence
        all_tools = set(baseline.keys()) | set(recent.keys())
        total_b = sum(baseline.values())
        total_r = sum(recent.values())

        p = {t: baseline.get(t, 0) / total_b for t in all_tools}
        q = {t: recent.get(t, 0) / total_r for t in all_tools}
        m = {t: (p[t] + q[t]) / 2 for t in all_tools}

        def kl(dist, ref):
            s = 0.0
            for t in all_tools:
                if dist[t] > 0 and ref[t] > 0:
                    s += dist[t] * math.log2(dist[t] / ref[t])
            return s

        jsd = (kl(p, m) + kl(q, m)) / 2
        return round(math.sqrt(max(jsd, 0)), 4)  # sqrt for 0-1 range

    async def get_health_report(self, hours: int = 24) -> HealthReport:
        """Compute all metrics and return a composite health report."""
        entropy = await self.compute_entropy(hours)
        throughput = await self.compute_throughput(hours)
        cycle = await self.compute_cycle_time(hours)
        defect = await self.compute_defect_rate(hours)
        utilization = await self.compute_utilization(hours)
        rework = await self.compute_rework_rate(hours)
        burn = await self.compute_budget_burn_rate(hours)
        drift = await self.compute_drift_score(hours)

        # Composite score (0-100): weighted combination
        # Lower entropy is better (if success-biased), lower defect is better, etc.
        score = 100.0
        score -= entropy * 15       # high entropy = unpredictable
        score -= defect * 30        # defects are bad
        score -= drift * 20         # drift from baseline
        score -= rework * 15        # rework is waste
        # Throughput bonus: cap at +10
        score += min(throughput["tasks_per_hour"] * 2, 10)
        score = max(0, min(100, score))

        report = HealthReport(
            entropy=entropy,
            throughput_tasks_per_hour=throughput["tasks_per_hour"],
            avg_cycle_time_seconds=cycle["avg_seconds"],
            defect_rate=defect,
            utilization=utilization,
            rework_rate=rework,
            budget_burn_rate=burn["tokens_per_hour"],
            drift_score=drift,
            overall_score=round(score, 1),
            computed_at=datetime.now(timezone.utc),
        )

        return report

    async def save_snapshot(self, report: HealthReport) -> str:
        """Persist a health report to DB."""
        from lovelace.db.models import health_snapshots

        snap_id = str(uuid.uuid4())
        await self._db.execute(
            health_snapshots.insert().values(
                id=snap_id,
                entropy=report.entropy,
                throughput_tasks_per_hour=report.throughput_tasks_per_hour,
                avg_cycle_time_seconds=report.avg_cycle_time_seconds,
                defect_rate=report.defect_rate,
                utilization=report.utilization,
                rework_rate=report.rework_rate,
                budget_burn_rate=report.budget_burn_rate,
                drift_score=report.drift_score,
                overall_score=report.overall_score,
            )
        )
        return snap_id

    async def get_recent_snapshots(self, limit: int = 10) -> list[dict]:
        """Get recent health snapshots for trend analysis."""
        from lovelace.db.models import health_snapshots

        return await self._db.fetch_all(
            select(health_snapshots)
            .order_by(health_snapshots.c.created_at.desc())
            .limit(limit)
        )
