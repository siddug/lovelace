"""Sandbox protocol — common interface for all sandbox implementations."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable


@dataclass
class ExecutionResult:
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool = False

    @property
    def success(self) -> bool:
        return self.exit_code == 0 and not self.timed_out


@runtime_checkable
class Sandbox(Protocol):
    """Common interface for both brain and execution sandboxes."""

    async def start(self) -> None:
        """Start the sandbox container/VM."""
        ...

    async def stop(self) -> None:
        """Stop and clean up the sandbox."""
        ...

    async def is_alive(self) -> bool:
        """Check if the sandbox is running."""
        ...

    async def execute(self, command: str, timeout: int = 60) -> ExecutionResult:
        """Execute a shell command inside the sandbox."""
        ...

    async def write_file(self, path: str, content: str) -> None:
        """Write a file inside the sandbox."""
        ...

    async def read_file(self, path: str) -> str:
        """Read a file from the sandbox."""
        ...

    async def list_files(self, path: str) -> list[str]:
        """List files in a directory inside the sandbox."""
        ...

    async def expose_port(self, port: int) -> str:
        """Expose a port from the sandbox. Returns the accessible URL."""
        ...
