"""Local sandbox — runs commands directly on host. For development/testing only."""

from __future__ import annotations

import asyncio
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path

from lovelace.sandbox.protocol import ExecutionResult

logger = logging.getLogger(__name__)


@dataclass
class LocalSandbox:
    """Sandbox that executes directly on the host machine.

    WARNING: No isolation. Use only for development/testing.
    """

    workspace: str = "/tmp/lovelace-workspace"
    _started: bool = field(default=False, repr=False)

    async def start(self) -> None:
        Path(self.workspace).mkdir(parents=True, exist_ok=True)
        self._started = True
        logger.info(f"Local sandbox started (workspace: {self.workspace})")

    async def stop(self) -> None:
        self._started = False
        logger.info("Local sandbox stopped")

    async def is_alive(self) -> bool:
        return self._started

    async def execute(self, command: str, timeout: int = 60) -> ExecutionResult:
        if not self._started:
            return ExecutionResult(exit_code=1, stdout="", stderr="Sandbox not running")

        try:
            proc = await asyncio.create_subprocess_shell(
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=self.workspace,
                env={**os.environ, "HOME": self.workspace},
            )
            try:
                stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.communicate()
                return ExecutionResult(
                    exit_code=124, stdout="", stderr="Command timed out", timed_out=True
                )

            return ExecutionResult(
                exit_code=proc.returncode or 0,
                stdout=stdout.decode(errors="replace"),
                stderr=stderr.decode(errors="replace"),
            )
        except Exception as e:
            return ExecutionResult(exit_code=1, stdout="", stderr=str(e))

    async def write_file(self, path: str, content: str) -> None:
        if not self._started:
            raise RuntimeError("Sandbox not running")

        # Resolve relative paths to workspace
        full_path = self._resolve(path)
        full_path.parent.mkdir(parents=True, exist_ok=True)
        full_path.write_text(content)

    async def read_file(self, path: str) -> str:
        if not self._started:
            raise RuntimeError("Sandbox not running")

        full_path = self._resolve(path)
        if not full_path.exists():
            raise FileNotFoundError(f"File not found: {path}")
        return full_path.read_text()

    async def list_files(self, path: str) -> list[str]:
        if not self._started:
            return []

        full_path = self._resolve(path)
        if not full_path.exists() or not full_path.is_dir():
            return []
        return sorted(p.name for p in full_path.iterdir())

    async def expose_port(self, port: int) -> str:
        return f"http://localhost:{port}"

    def _resolve(self, path: str) -> Path:
        """Resolve a path — absolute paths stay absolute, relative go to workspace."""
        p = Path(path)
        if p.is_absolute():
            return p
        return Path(self.workspace) / p
