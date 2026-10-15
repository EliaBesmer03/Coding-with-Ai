"""Docker sandbox for generated code: the only place that starts containers.

Every command is an argument list (no shell). Containers run without network unless asked,
with memory/CPU/pid limits, no capabilities, a non-root user, a read-only root filesystem and
only the mounts the caller passes. Without a reachable daemon nothing runs on the host:
`SandboxUnavailableError` tells the developer to start Docker Desktop.
"""

import asyncio
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol
from uuid import uuid4

from pydantic import BaseModel


class AdapterError(Exception):
    """Base class for python-adapter errors."""


class SandboxUnavailableError(AdapterError):
    pass


class SandboxError(AdapterError):
    pass


@dataclass(frozen=True)
class Mount:
    source: Path
    target: str
    read_only: bool = True


@dataclass(frozen=True)
class Limits:
    memory: str = "1g"
    cpus: float = 2.0
    pids: int = 256
    timeout_s: float = 300


@dataclass(frozen=True)
class _Process:
    exit_code: int | None
    output: str
    timed_out: bool
    duration_s: float = field(default=0.0)


class RunResult(BaseModel):
    name: str  # container name, e.g. for diagnostics
    exit_code: int | None  # None when the run timed out
    timed_out: bool
    output: str  # tail of combined stdout/stderr
    duration_s: float


class Sandbox:
    def __init__(self, docker: str = "docker", output_limit: int = 65_536) -> None:
        self.docker = docker
        self.output_limit = output_limit

    async def ensure_available(self) -> None:
        try:
            result = await self._exec([self.docker, "info", "--format", "{{.ServerVersion}}"], 20)
        except FileNotFoundError as exc:
            raise SandboxUnavailableError(
                "The docker CLI was not found. Install and start Docker Desktop to run "
                "generated code; aise never runs it directly on your machine."
            ) from exc
        if result.timed_out or result.exit_code != 0:
            raise SandboxUnavailableError(
                "The Docker daemon is not reachable - start Docker Desktop and try again "
                f"({result.output.strip()[-200:]})"
            )

    def run_command(
        self,
        image: str,
        command: list[str],
        mounts: list[Mount],
        limits: Limits,
        name: str,
        network: bool = False,
        ports: dict[int, int] | None = None,
        env: dict[str, str] | None = None,
        workdir: str | None = None,
    ) -> list[str]:
        args = [self.docker, "run", "--rm", "--name", name]
        if not network:
            args += ["--network", "none"]
        args += [
            "--memory", limits.memory, "--memory-swap", limits.memory,
            "--cpus", str(limits.cpus), "--pids-limit", str(limits.pids),
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--user", "1000:1000", "--read-only", "--tmpfs", "/tmp:rw,size=64m",
        ]  # fmt: skip
        for mount in mounts:
            source = str(mount.source)
            if any(ch in source or ch in mount.target for ch in ",\n="):
                raise SandboxError(f"refusing mount path with ',', '=' or newline: {source!r}")
            spec = f"type=bind,source={source},target={mount.target}"
            args += ["--mount", f"{spec},readonly" if mount.read_only else spec]
        for host, container in (ports or {}).items():
            args += ["--publish", f"127.0.0.1:{host}:{container}"]
        for key, value in (env or {}).items():
            args += ["--env", f"{key}={value}"]
        if workdir:
            args += ["--workdir", workdir]
        return [*args, image, *command]

    async def run(
        self,
        image: str,
        command: list[str],
        mounts: list[Mount],
        limits: Limits,
        network: bool = False,
        ports: dict[int, int] | None = None,
        env: dict[str, str] | None = None,
        workdir: str | None = None,
    ) -> RunResult:
        await self.ensure_available()
        name = f"aise-{uuid4().hex[:12]}"
        args = self.run_command(image, command, mounts, limits, name, network, ports, env, workdir)
        result = await self._exec(args, limits.timeout_s)
        if result.timed_out:
            await self._exec([self.docker, "kill", name], 30)
        return RunResult(
            name=name,
            exit_code=None if result.timed_out else result.exit_code,
            timed_out=result.timed_out,
            output=result.output,
            duration_s=result.duration_s,
        )

    async def image_exists(self, tag: str) -> bool:
        result = await self._exec([self.docker, "image", "inspect", "--format", "{{.Id}}", tag], 30)
        return result.exit_code == 0

    async def build(self, context: Path, dockerfile: str, tag: str, timeout_s: float = 900) -> str:
        """Build `tag` from `dockerfile` (via stdin) and `context`; returns the output tail."""
        await self.ensure_available()
        args = [self.docker, "build", "--tag", tag, "--file", "-", str(context)]
        result = await self._exec(args, timeout_s, stdin=dockerfile)
        if result.timed_out:
            raise SandboxError(f"docker build of {tag} timed out after {timeout_s:.0f}s")
        if result.exit_code != 0:
            raise SandboxError(f"docker build of {tag} failed:\n{result.output[-4000:]}")
        return result.output

    async def _exec(self, args: list[str], timeout_s: float, stdin: str | None = None) -> _Process:
        started = time.monotonic()
        process = await asyncio.create_subprocess_exec(
            *args,
            stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        try:
            raw, _ = await asyncio.wait_for(
                process.communicate(stdin.encode() if stdin is not None else None), timeout_s
            )
        except TimeoutError:
            process.kill()
            await process.wait()
            return _Process(None, "", True, time.monotonic() - started)
        output = raw.decode(errors="replace")[-self.output_limit :]
        return _Process(process.returncode, output, False, time.monotonic() - started)


class SandboxLike(Protocol):
    """What the adapters need from a sandbox (lets tests substitute a fake)."""

    async def ensure_available(self) -> None: ...
    async def image_exists(self, tag: str) -> bool: ...
    async def build(
        self, context: Path, dockerfile: str, tag: str, timeout_s: float = 900
    ) -> str: ...
    async def run(
        self,
        image: str,
        command: list[str],
        mounts: list[Mount],
        limits: Limits,
        network: bool = False,
        ports: dict[int, int] | None = None,
        env: dict[str, str] | None = None,
        workdir: str | None = None,
    ) -> RunResult: ...
