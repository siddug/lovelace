"""Cross-task tools — allow agent to interact with other tasks."""

from __future__ import annotations

import json
from typing import Any, TYPE_CHECKING

from lovelace.tools.registry import Tool, ToolParameter

if TYPE_CHECKING:
    from lovelace.db.database import Database


def create_tasks_list_tool(db: Database) -> Tool:
    async def tasks_list(status: str = "") -> str:
        from lovelace.db.models import tasks
        from sqlalchemy import select

        query = select(tasks.c.id, tasks.c.title, tasks.c.status, tasks.c.created_at)
        if status:
            query = query.where(tasks.c.status == status)
        query = query.order_by(tasks.c.created_at.desc()).limit(20)

        rows = await db.fetch_all(query)
        if not rows:
            return "No tasks found."
        return json.dumps(rows, default=str, indent=2)

    return Tool(
        name="tasks_list",
        description="List recent tasks. Optionally filter by status (pending, in_progress, completed, failed, paused).",
        parameters=[
            ToolParameter(
                name="status",
                type="string",
                description="Filter by status (optional)",
                required=False,
            ),
        ],
        execute=tasks_list,
        dangerous=False,
    )


def create_tasks_get_tool(db: Database) -> Tool:
    async def tasks_get(task_id: str) -> str:
        from lovelace.db.models import tasks, messages
        from sqlalchemy import select

        task = await db.fetch_one(select(tasks).where(tasks.c.id == task_id))
        if not task:
            return f"Task {task_id} not found."

        msgs = await db.fetch_all(
            select(messages)
            .where(messages.c.task_id == task_id)
            .order_by(messages.c.created_at)
            .limit(50)
        )
        result = {"task": task, "messages": msgs}
        return json.dumps(result, default=str, indent=2)

    return Tool(
        name="tasks_get",
        description="Get full details of a specific task including its message history.",
        parameters=[
            ToolParameter(name="task_id", type="string", description="The task ID to retrieve"),
        ],
        execute=tasks_get,
        dangerous=False,
    )


def create_tasks_create_tool(orchestrator: Any) -> Tool:
    """Create a tool that lets the agent spawn sub-tasks."""

    async def tasks_create(title: str, message: str) -> str:
        task_id = await orchestrator.create_task(
            title=title,
            trigger="agent",
            approval_mode="auto",
        )
        await orchestrator.add_message(task_id, "user", message)
        return json.dumps({"task_id": task_id, "title": title, "status": "created"})

    return Tool(
        name="tasks_create",
        description="Create a new sub-task. The task will be queued for execution.",
        parameters=[
            ToolParameter(name="title", type="string", description="Short title for the task"),
            ToolParameter(name="message", type="string", description="The initial user message / instructions for the task"),
        ],
        execute=tasks_create,
        dangerous=False,
    )


def create_tasks_send_tool(orchestrator: Any) -> Tool:
    """Create a tool that lets the agent send a message to another task."""

    async def tasks_send(task_id: str, message: str) -> str:
        from lovelace.db.models import tasks
        from sqlalchemy import select

        task = await orchestrator.db.fetch_one(
            select(tasks).where(tasks.c.id == task_id)
        )
        if not task:
            return f"Task {task_id} not found."

        await orchestrator.add_message(task_id, "user", message)
        return json.dumps({"task_id": task_id, "status": "message_sent"})

    return Tool(
        name="tasks_send",
        description="Send a message to an existing task's conversation.",
        parameters=[
            ToolParameter(name="task_id", type="string", description="The task ID to send a message to"),
            ToolParameter(name="message", type="string", description="The message content to send"),
        ],
        execute=tasks_send,
        dangerous=False,
    )
