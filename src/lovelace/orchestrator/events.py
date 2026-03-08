"""Event bus — in-process asyncio pub/sub with DB audit logging."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Awaitable, TYPE_CHECKING

if TYPE_CHECKING:
    from lovelace.traces.logger import TraceLogger

logger = logging.getLogger(__name__)


@dataclass
class Event:
    type: str
    payload: dict[str, Any] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


# Handler can be sync or async
EventHandler = Callable[[Event], Any]


class EventBus:
    """In-process async event bus with audit logging.

    All events are logged to DB via TraceLogger for audit trail.
    Handlers are called concurrently for each event.
    """

    def __init__(self, trace_logger: TraceLogger | None = None):
        self._handlers: dict[str, list[EventHandler]] = {}
        self._trace_logger = trace_logger
        self._global_handlers: list[EventHandler] = []

    def subscribe(self, event_type: str, handler: EventHandler) -> None:
        """Subscribe to a specific event type."""
        if event_type not in self._handlers:
            self._handlers[event_type] = []
        self._handlers[event_type].append(handler)

    def subscribe_all(self, handler: EventHandler) -> None:
        """Subscribe to all events (wildcard)."""
        self._global_handlers.append(handler)

    def unsubscribe(self, event_type: str, handler: EventHandler) -> None:
        """Unsubscribe from an event type."""
        if event_type in self._handlers:
            self._handlers[event_type] = [
                h for h in self._handlers[event_type] if h is not handler
            ]

    async def emit(self, event_type: str, payload: dict[str, Any] | None = None) -> None:
        """Emit an event — notify all subscribers and log to DB."""
        event = Event(type=event_type, payload=payload or {})

        # Log to DB
        if self._trace_logger:
            try:
                await self._trace_logger.log_event(event_type, payload)
            except Exception as e:
                logger.error(f"Failed to log event {event_type}: {e}")

        # Collect handlers
        handlers = list(self._global_handlers)
        if event_type in self._handlers:
            handlers.extend(self._handlers[event_type])

        # Also match wildcards: "task.*" matches "task.created"
        prefix = event_type.rsplit(".", 1)[0] + ".*" if "." in event_type else None
        if prefix and prefix in self._handlers:
            handlers.extend(self._handlers[prefix])

        # Call all handlers concurrently
        if handlers:
            tasks = []
            for handler in handlers:
                try:
                    result = handler(event)
                    if asyncio.iscoroutine(result):
                        tasks.append(asyncio.ensure_future(result))
                except Exception as e:
                    logger.error(f"Event handler error for {event_type}: {e}")

            if tasks:
                results = await asyncio.gather(*tasks, return_exceptions=True)
                for r in results:
                    if isinstance(r, Exception):
                        logger.error(f"Async event handler error for {event_type}: {r}")

    async def emit_nowait(self, event_type: str, payload: dict[str, Any] | None = None) -> None:
        """Fire-and-forget event emission."""
        asyncio.create_task(self.emit(event_type, payload))
