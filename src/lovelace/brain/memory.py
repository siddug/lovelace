"""Three-tier memory manager: working, episodic, long-term."""

from __future__ import annotations

import json
import uuid
from typing import TYPE_CHECKING

from sqlalchemy import select, func

if TYPE_CHECKING:
    from lovelace.db.database import Database


class MemoryManager:
    """Manages three tiers of agent memory.

    - Working: per-task message history (stored in messages table, managed by context engine)
    - Episodic: summaries of completed tasks, searchable
    - Long-term: stable facts, preferences, patterns — agent-writable, human-editable, versioned
    """

    def __init__(self, db: Database):
        self._db = db

    # ── Long-term memory ──────────────────────────────────────────────

    async def get_long_term(self) -> str:
        """Get the latest long-term memory content."""
        from lovelace.db.models import memory_long_term

        row = await self._db.fetch_one(
            select(memory_long_term)
            .order_by(memory_long_term.c.version.desc())
            .limit(1)
        )
        return row["content"] if row else ""

    async def update_long_term(self, content: str) -> int:
        """Add a new version of long-term memory. Returns version number."""
        from lovelace.db.models import memory_long_term

        # Get current max version
        result = await self._db.fetch_one(
            select(func.max(memory_long_term.c.version).label("max_v"))
        )
        current = (result.get("max_v") or 0) if result else 0
        new_version = current + 1

        await self._db.execute(
            memory_long_term.insert().values(
                id=str(uuid.uuid4()),
                content=content,
                version=new_version,
            )
        )
        return new_version

    async def get_long_term_version(self, version: int) -> str | None:
        """Get a specific version of long-term memory."""
        from lovelace.db.models import memory_long_term

        row = await self._db.fetch_one(
            select(memory_long_term).where(memory_long_term.c.version == version)
        )
        return row["content"] if row else None

    # ── Episodic memory ───────────────────────────────────────────────

    async def save_episode(self, task_id: str, summary: str) -> str:
        """Save a task summary as an episodic memory. Returns episode ID."""
        from lovelace.db.models import memory_episodic

        episode_id = str(uuid.uuid4())
        await self._db.execute(
            memory_episodic.insert().values(
                id=episode_id,
                task_id=task_id,
                summary=summary,
            )
        )
        return episode_id

    async def search_episodic(self, query: str, top_k: int = 5) -> list[dict]:
        """Search episodic memories by keyword match.

        TODO: Replace with embedding-based search when embeddings are available.
        For now, uses simple SQL LIKE matching.
        """
        from lovelace.db.models import memory_episodic

        # Simple keyword search — will be replaced with vector search
        rows = await self._db.fetch_all(
            select(memory_episodic)
            .where(memory_episodic.c.summary.like(f"%{query}%"))
            .order_by(memory_episodic.c.created_at.desc())
            .limit(top_k)
        )
        return rows

    async def get_recent_episodes(self, limit: int = 10) -> list[dict]:
        """Get the most recent episodic memories."""
        from lovelace.db.models import memory_episodic

        return await self._db.fetch_all(
            select(memory_episodic)
            .order_by(memory_episodic.c.created_at.desc())
            .limit(limit)
        )

    # ── Working memory helpers ────────────────────────────────────────

    async def get_task_message_count(self, task_id: str) -> int:
        """Count messages in a task's working memory."""
        from lovelace.db.models import messages

        result = await self._db.fetch_one(
            select(func.count().label("count"))
            .select_from(messages)
            .where(messages.c.task_id == task_id)
        )
        return (result.get("count") or 0) if result else 0

    async def summarize_task(self, task_id: str) -> str:
        """Create a brief summary of a task for episodic storage.

        Uses the task title + first/last few messages. A proper implementation
        would use a smaller LLM for summarization.
        """
        from lovelace.db.models import tasks, messages

        task = await self._db.fetch_one(
            select(tasks).where(tasks.c.id == task_id)
        )
        if not task:
            return ""

        msgs = await self._db.fetch_all(
            select(messages.c.role, messages.c.content)
            .where(messages.c.task_id == task_id)
            .order_by(messages.c.created_at)
        )

        # Build a simple summary
        parts = [f"Task: {task['title']} (status: {task['status']})"]
        if msgs:
            # First user message
            user_msgs = [m for m in msgs if m["role"] == "user"]
            if user_msgs:
                parts.append(f"Request: {user_msgs[0]['content'][:200]}")
            # Last assistant message
            asst_msgs = [m for m in msgs if m["role"] == "assistant"]
            if asst_msgs:
                parts.append(f"Result: {asst_msgs[-1]['content'][:200]}")

        parts.append(f"Tokens used: {task.get('tokens_used', 0)}")
        return " | ".join(parts)
