"""Docker-based sandbox implementation."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field

import docker
from docker.errors import NotFound
from docker.models.containers import Container

from lovelace.sandbox.protocol import ExecutionResult

logger = logging.getLogger(__name__)


@dataclass
class DockerSandbox:
    """Sandbox backed by a Docker container."""

    image: str
    name: str
    cpus: int = 2
    memory_mb: int = 2048
    mounts: list[dict] = field(default_factory=list)
    network_mode: str = "none"  # no network by default
    environment: dict[str, str] = field(default_factory=dict)

    _client: docker.DockerClient | None = field(default=None, repr=False)
    _container: Container | None = field(default=None, repr=False)

    def _get_client(self) -> docker.DockerClient:
        if self._client is None:
            self._client = docker.from_env()
        return self._client

    async def start(self) -> None:
        client = self._get_client()

        # Remove existing container with same name if any
        try:
            old = client.containers.get(self.name)
            old.remove(force=True)
        except NotFound:
            pass

        # Ensure image exists
        try:
            client.images.get(self.image)
        except docker.errors.ImageNotFound:
            logger.info(f"Pulling image {self.image}...")
            client.images.pull(self.image)

        volume_binds = {}
        for m in self.mounts:
            volume_binds[m["source"]] = {
                "bind": m["target"],
                "mode": m.get("mode", "rw"),
            }

        self._container = client.containers.run(
            self.image,
            command="sleep infinity",
            name=self.name,
            detach=True,
            remove=False,
            nano_cpus=int(self.cpus * 1e9),
            mem_limit=f"{self.memory_mb}m",
            network_mode=self.network_mode,
            volumes=volume_binds,
            environment=self.environment,
        )
        logger.info(f"Started sandbox container: {self.name}")

    async def stop(self) -> None:
        if self._container:
            try:
                self._container.stop(timeout=5)
                self._container.remove(force=True)
            except Exception as e:
                logger.warning(f"Error stopping sandbox {self.name}: {e}")
            self._container = None

    async def is_alive(self) -> bool:
        if not self._container:
            return False
        try:
            self._container.reload()
            return self._container.status == "running"
        except Exception:
            return False

    async def execute(self, command: str, timeout: int = 60) -> ExecutionResult:
        if not self._container:
            return ExecutionResult(exit_code=1, stdout="", stderr="Sandbox not running")

        try:
            result = await asyncio.wait_for(
                asyncio.to_thread(
                    self._container.exec_run,
                    ["bash", "-c", command],
                    demux=True,
                ),
                timeout=timeout,
            )
            stdout = result.output[0].decode() if result.output[0] else ""
            stderr = result.output[1].decode() if result.output[1] else ""
            return ExecutionResult(
                exit_code=result.exit_code,
                stdout=stdout,
                stderr=stderr,
            )
        except asyncio.TimeoutError:
            return ExecutionResult(
                exit_code=124, stdout="", stderr="Command timed out", timed_out=True
            )
        except Exception as e:
            return ExecutionResult(exit_code=1, stdout="", stderr=str(e))

    async def write_file(self, path: str, content: str) -> None:
        import tarfile
        import io

        if not self._container:
            raise RuntimeError("Sandbox not running")

        # Create a tar archive in memory with the file
        data = content.encode()
        tarstream = io.BytesIO()
        with tarfile.open(fileobj=tarstream, mode="w") as tar:
            info = tarfile.TarInfo(name=path.split("/")[-1])
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        tarstream.seek(0)

        # Extract directory path
        dir_path = "/".join(path.split("/")[:-1])
        if dir_path:
            await self.execute(f"mkdir -p {dir_path}")

        await asyncio.to_thread(self._container.put_archive, dir_path or "/", tarstream)

    async def read_file(self, path: str) -> str:
        result = await self.execute(f"cat {path}")
        if not result.success:
            raise FileNotFoundError(f"Cannot read {path}: {result.stderr}")
        return result.stdout

    async def list_files(self, path: str) -> list[str]:
        result = await self.execute(f"ls -1 {path}")
        if not result.success:
            return []
        return [f for f in result.stdout.strip().split("\n") if f]

    async def expose_port(self, port: int) -> str:
        # For Docker, we'd need to recreate with port mapping or use a proxy.
        # For now, return a placeholder — real implementation in Phase 3.
        logger.warning("Port exposure not yet implemented for DockerSandbox")
        return f"http://localhost:{port}"
