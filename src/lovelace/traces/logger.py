"""Trace logger — records every agent turn to the database."""

from __future__ import annotations

import uuid
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from lovelace.db.database import Database


class TraceLogger:
    def __init__(self, db: Database):
        self._db = db

    async def log_turn(
        self,
        task_id: str,
        loop_id: str,
        turn_number: int,
        input_messages: list[dict] | None = None,
        output_message: dict | None = None,
        tool_calls: list[dict] | None = None,
        tokens_used: int = 0,
        duration_ms: int = 0,
        error: str | None = None,
    ) -> str:
        from lovelace.db.models import traces

        trace_id = str(uuid.uuid4())
        await self._db.execute(
            traces.insert().values(
                id=trace_id,
                task_id=task_id,
                loop_id=loop_id,
                turn_number=turn_number,
                input_messages=input_messages,
                output_message=output_message,
                tool_calls=tool_calls,
                tokens_used=tokens_used,
                duration_ms=duration_ms,
                error=error,
            )
        )
        return trace_id

    async def log_event(self, event_type: str, payload: Any = None) -> str:
        from lovelace.db.models import events

        event_id = str(uuid.uuid4())
        await self._db.execute(
            events.insert().values(
                id=event_id,
                event_type=event_type,
                payload=payload,
            )
        )
        return event_id

    async def log_metric(self, name: str, value: float, tags: dict | None = None) -> str:
        from lovelace.db.models import metrics

        metric_id = str(uuid.uuid4())
        await self._db.execute(
            metrics.insert().values(
                id=metric_id,
                name=name,
                value=value,
                tags=tags,
            )
        )
        return metric_id
