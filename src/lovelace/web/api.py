"""REST API routes for Lovelace."""

from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

logger = logging.getLogger(__name__)
router = APIRouter(tags=["api"])


def _get_orchestrator(request: Request):
    orch = request.app.state.orchestrator
    if orch is None:
        raise HTTPException(503, "Orchestrator not available")
    return orch


# ── Request/Response models ──────────────────────────────────────────

class TaskCreate(BaseModel):
    title: str
    message: str = ""
    trigger: str = "api"
    approval_mode: str = "semi_auto"


class TaskRun(BaseModel):
    message: str


class MessageCreate(BaseModel):
    role: str = "user"
    content: str


class LongTermMemoryUpdate(BaseModel):
    content: str


class SoulUpdate(BaseModel):
    content: str
    source: str = "soul"  # "soul" or "rules"


class CronJobCreate(BaseModel):
    expression: str
    task_template: dict
    timezone: str = "UTC"
    approval_mode: str = "auto"


# ── Tasks ─────────────────────────────────────────────────────────────

@router.get("/tasks")
async def list_tasks(request: Request, status: str = ""):
    orch = _get_orchestrator(request)
    from lovelace.db.models import tasks
    from sqlalchemy import select

    query = select(tasks).order_by(tasks.c.created_at.desc()).limit(50)
    if status:
        query = query.where(tasks.c.status == status)

    rows = await orch.db.fetch_all(query)
    return [dict(r) for r in rows]


@router.post("/tasks")
async def create_task(request: Request, body: TaskCreate):
    orch = _get_orchestrator(request)
    task_id = await orch.create_task(
        title=body.title,
        trigger=body.trigger,
        approval_mode=body.approval_mode,
    )
    if body.message:
        await orch.add_message(task_id, "user", body.message)
    return {"task_id": task_id}


@router.get("/tasks/{task_id}")
async def get_task(request: Request, task_id: str):
    orch = _get_orchestrator(request)
    from lovelace.db.models import tasks
    from sqlalchemy import select

    task = await orch.db.fetch_one(
        select(tasks).where(tasks.c.id == task_id)
    )
    if not task:
        raise HTTPException(404, "Task not found")
    return dict(task)


@router.get("/tasks/{task_id}/messages")
async def get_task_messages(request: Request, task_id: str):
    orch = _get_orchestrator(request)
    messages = await orch.get_task_messages(task_id)
    return messages


@router.post("/tasks/{task_id}/run")
async def run_task(request: Request, task_id: str, body: TaskRun):
    orch = _get_orchestrator(request)
    result = await orch.run_task(task_id, body.message)
    return {
        "task_id": result.task_id,
        "status": result.status,
        "final_message": result.final_message,
        "total_tokens": result.total_tokens,
        "turns": len(result.turns),
    }


@router.post("/tasks/{task_id}/messages")
async def add_message(request: Request, task_id: str, body: MessageCreate):
    orch = _get_orchestrator(request)
    msg_id = await orch.add_message(task_id, body.role, body.content)
    return {"message_id": msg_id}


# ── Memory ────────────────────────────────────────────────────────────

@router.get("/memory/long-term")
async def get_long_term_memory(request: Request):
    orch = _get_orchestrator(request)
    content = await orch.memory.get_long_term()
    return {"content": content}


@router.put("/memory/long-term")
async def update_long_term_memory(request: Request, body: LongTermMemoryUpdate):
    orch = _get_orchestrator(request)
    version = await orch.memory.update_long_term(body.content)
    return {"version": version}


@router.get("/memory/episodes")
async def list_episodes(request: Request, limit: int = 20):
    orch = _get_orchestrator(request)
    episodes = await orch.memory.get_recent_episodes(limit=limit)
    return [dict(e) for e in episodes]


@router.get("/memory/episodes/search")
async def search_episodes(request: Request, q: str = "", limit: int = 10):
    orch = _get_orchestrator(request)
    if not q:
        return []
    results = await orch.memory.search_episodic(q, top_k=limit)
    return [dict(r) for r in results]


# ── Soul ──────────────────────────────────────────────────────────────

@router.get("/soul")
async def get_soul(request: Request):
    orch = _get_orchestrator(request)
    return {
        "soul": orch.soul.load_soul(),
        "rules": orch.soul.load_rules(),
        "system_prompt": orch.soul.get_system_prompt(),
    }


@router.put("/soul")
async def update_soul(request: Request, body: SoulUpdate):
    orch = _get_orchestrator(request)
    if body.source == "soul":
        version = await orch.soul.update_soul(body.content)
    elif body.source == "rules":
        version = await orch.soul.update_rules(body.content)
    else:
        raise HTTPException(400, "source must be 'soul' or 'rules'")
    return {"version": version}


# ── Cron ──────────────────────────────────────────────────────────────

@router.get("/cron")
async def list_cron_jobs(request: Request):
    orch = _get_orchestrator(request)
    if not hasattr(orch, "cron") or orch.cron is None:
        return []
    jobs = await orch.cron.list_jobs()
    return [dict(j) for j in jobs]


@router.post("/cron")
async def create_cron_job(request: Request, body: CronJobCreate):
    orch = _get_orchestrator(request)
    if not hasattr(orch, "cron") or orch.cron is None:
        raise HTTPException(503, "Cron manager not available")
    job_id = await orch.cron.add_job(
        expression=body.expression,
        task_template=body.task_template,
        timezone_str=body.timezone,
        approval_mode=body.approval_mode,
    )
    return {"job_id": job_id}


@router.delete("/cron/{job_id}")
async def delete_cron_job(request: Request, job_id: str):
    orch = _get_orchestrator(request)
    if not hasattr(orch, "cron") or orch.cron is None:
        raise HTTPException(503, "Cron manager not available")
    await orch.cron.remove_job(job_id)
    return {"status": "removed"}


# ── Metrics ───────────────────────────────────────────────────────────

@router.get("/metrics")
async def get_metrics(request: Request, limit: int = 100):
    orch = _get_orchestrator(request)
    from lovelace.db.models import metrics
    from sqlalchemy import select

    rows = await orch.db.fetch_all(
        select(metrics).order_by(metrics.c.created_at.desc()).limit(limit)
    )
    return [dict(r) for r in rows]


@router.get("/metrics/budget")
async def get_budget_summary(request: Request):
    orch = _get_orchestrator(request)
    from lovelace.db.models import budget_usage
    from sqlalchemy import select, func

    row = await orch.db.fetch_one(
        select(
            func.sum(budget_usage.c.tokens_used).label("total_tokens"),
            func.count().label("total_loops"),
        )
    )
    return {
        "total_tokens_used": row["total_tokens"] or 0 if row else 0,
        "total_loops": row["total_loops"] or 0 if row else 0,
    }


# ── Events ────────────────────────────────────────────────────────────

@router.get("/events")
async def list_events(request: Request, limit: int = 50):
    orch = _get_orchestrator(request)
    from lovelace.db.models import events
    from sqlalchemy import select

    rows = await orch.db.fetch_all(
        select(events).order_by(events.c.created_at.desc()).limit(limit)
    )
    return [dict(r) for r in rows]


# ── Health ────────────────────────────────────────────────────────────

@router.get("/health")
async def health(request: Request):
    orch = request.app.state.orchestrator
    return {
        "status": "ok" if orch and orch._running else "degraded",
        "version": "0.1.0",
    }


@router.get("/health/report")
async def health_report(request: Request, hours: int = 24):
    orch = _get_orchestrator(request)
    report = await orch.health_monitor.get_health_report(hours)
    return {
        "entropy": report.entropy,
        "throughput_tasks_per_hour": report.throughput_tasks_per_hour,
        "avg_cycle_time_seconds": report.avg_cycle_time_seconds,
        "defect_rate": report.defect_rate,
        "utilization": report.utilization,
        "rework_rate": report.rework_rate,
        "budget_burn_rate": report.budget_burn_rate,
        "drift_score": report.drift_score,
        "overall_score": report.overall_score,
        "computed_at": report.computed_at.isoformat(),
    }


@router.get("/health/snapshots")
async def health_snapshots(request: Request, limit: int = 20):
    orch = _get_orchestrator(request)
    rows = await orch.health_monitor.get_recent_snapshots(limit=limit)
    return [dict(r) for r in rows]


@router.post("/health/snapshot")
async def take_health_snapshot(request: Request, hours: int = 24):
    orch = _get_orchestrator(request)
    report = await orch.health_monitor.get_health_report(hours)
    snap_id = await orch.health_monitor.save_snapshot(report)
    return {"snapshot_id": snap_id, "overall_score": report.overall_score}


# ── Agent Versions ────────────────────────────────────────────────────

@router.get("/versions")
async def list_versions(request: Request, limit: int = 20):
    orch = _get_orchestrator(request)
    rows = await orch.self_update.list_versions(limit=limit)
    return [dict(r) for r in rows]


# ── Skills ────────────────────────────────────────────────────────────

@router.get("/skills")
async def list_skills(request: Request):
    orch = _get_orchestrator(request)
    return orch.skill_manager.list_skills()
