"""Entry point protocol — pluggable message sources."""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class EntryPoint(Protocol):
    """Interface for message sources (CLI, Web, Telegram, Slack, etc.).

    An entry point receives messages from an external source and
    funnels them into the orchestrator as tasks.
    """

    async def start(self, orchestrator: Any) -> None:
        """Start listening for messages."""
        ...

    async def stop(self) -> None:
        """Stop listening."""
        ...

    @property
    def name(self) -> str:
        """Human-readable name for this entry point."""
        ...
