import asyncio
import stat
import subprocess
from pathlib import Path

import pytest

from aise.adapters.sandbox import (
    Limits,
    Mount,
    Sandbox,
    SandboxError,
    SandboxUnavailableError,
)

IMAGE = "python:3.12-slim"


def fake_docker(tmp_path: Path, body: str) -> Path:
    """A stand-in `docker` binary: logs its arguments, then runs `body` (sh)."""
    script = tmp_path / "docker"
    log = tmp_path / "docker.log"
    script.write_text(f'#!/bin/sh\necho "$@" >> {log}\n{body}\n')
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script


def calls(tmp_path: Path) -> list[str]:
    log = tmp_path / "docker.log"
    return log.read_text().splitlines() if log.exists() else []


def test_run_command_applies_every_limit_and_mount(tmp_path: Path) -> None:
    sandbox = Sandbox()
    work, out = tmp_path / "work", tmp_path / "out"

    command = sandbox.run_command(
        image="aise-test/todo:abc",
        command=["python", "-m", "pytest"],
        mounts=[Mount(work, "/work"), Mount(out, "/out", read_only=False)],
        limits=Limits(memory="512m", cpus=1.5, pids=128, timeout_s=60),
        name="aise-123",
        env={"PYTHONPATH": "/work/src"},
        workdir="/work",
    )

    assert command == [
        "docker", "run", "--rm", "--name", "aise-123",
        "--network", "none",
        "--memory", "512m", "--memory-swap", "512m",
        "--cpus", "1.5", "--pids-limit", "128",
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--user", "1000:1000", "--read-only", "--tmpfs", "/tmp:rw,size=64m",
        "--mount", f"type=bind,source={work},target=/work,readonly",
        "--mount", f"type=bind,source={out},target=/out",
        "--env", "PYTHONPATH=/work/src",
        "--workdir", "/work",
        "aise-test/todo:abc", "python", "-m", "pytest",
    ]  # fmt: skip


def test_network_and_published_ports_only_when_asked() -> None:
    command = Sandbox().run_command(
        image="app",
        command=[],
        mounts=[],
        limits=Limits(),
        name="n",
        network=True,
        ports={8000: 8000},
    )

    assert "--network" not in command
    assert command[command.index("--publish") + 1] == "127.0.0.1:8000:8000"


@pytest.mark.parametrize("bad", ["/tmp/a,target=/etc", "/tmp/a\nb"])
def test_mount_paths_that_could_inject_options_are_rejected(bad: str) -> None:
    with pytest.raises(SandboxError, match="mount"):
        Sandbox().run_command(
            image="x", command=[], mounts=[Mount(Path(bad), "/work")], limits=Limits(), name="n"
        )


async def test_missing_docker_binary_is_reported_as_unavailable(tmp_path: Path) -> None:
    sandbox = Sandbox(docker=str(tmp_path / "no-such-docker"))

    with pytest.raises(SandboxUnavailableError, match="Docker Desktop"):
        await sandbox.ensure_available()


async def test_stopped_daemon_is_reported_as_unavailable(tmp_path: Path) -> None:
    docker = fake_docker(tmp_path, 'echo "Cannot connect to the Docker daemon" >&2; exit 1')

    with pytest.raises(SandboxUnavailableError, match="start Docker Desktop"):
        await Sandbox(docker=str(docker)).ensure_available()


async def test_run_returns_exit_code_and_output(tmp_path: Path) -> None:
    docker = fake_docker(
        tmp_path, 'case "$1" in info) exit 0;; run) echo "3 passed"; exit 1;; esac'
    )

    result = await Sandbox(docker=str(docker)).run(
        image="img", command=["pytest"], mounts=[], limits=Limits(timeout_s=5)
    )

    assert (result.exit_code, result.timed_out) == (1, False)
    assert result.output.strip() == "3 passed"


async def test_timeout_kills_the_container(tmp_path: Path) -> None:
    docker = fake_docker(tmp_path, 'case "$1" in info|kill) exit 0;; run) sleep 5;; esac')

    result = await Sandbox(docker=str(docker)).run(
        image="img", command=["sleep"], mounts=[], limits=Limits(timeout_s=0.5)
    )

    assert result.timed_out
    assert result.exit_code is None
    run_line = next(c for c in calls(tmp_path) if c.startswith("run"))
    name = run_line.split("--name ")[1].split()[0]
    assert f"kill {name}" in calls(tmp_path)


async def test_output_is_capped_to_its_tail(tmp_path: Path) -> None:
    docker = fake_docker(tmp_path, 'case "$1" in info) exit 0;; run) seq 1 20000; echo END;; esac')

    result = await Sandbox(docker=str(docker), output_limit=100).run(
        image="img", command=[], mounts=[], limits=Limits(timeout_s=10)
    )

    assert len(result.output) <= 100
    assert result.output.endswith("END\n")


async def test_failed_build_raises_with_output(tmp_path: Path) -> None:
    docker = fake_docker(
        tmp_path, 'case "$1" in info) exit 0;; build) echo "no such package"; exit 1;; esac'
    )

    with pytest.raises(SandboxError, match="no such package"):
        await Sandbox(docker=str(docker)).build(tmp_path, "FROM scratch\n", tag="x:1")


# --- real Docker -------------------------------------------------------------------


@pytest.mark.docker
async def test_docker_network_is_blocked_by_default() -> None:
    code = "import socket; socket.create_connection(('1.1.1.1', 53), timeout=3)"
    result = await Sandbox().run(
        image=IMAGE, command=["python", "-c", code], mounts=[], limits=Limits(timeout_s=60)
    )

    assert result.exit_code not in (0, None)
    assert "Network is unreachable" in result.output or "Errno" in result.output


@pytest.mark.docker
async def test_docker_read_only_mount_cannot_be_written(tmp_path: Path) -> None:
    work = tmp_path / "work"
    work.mkdir()
    (work / "keep.txt").write_text("original")
    code = "open('/work/keep.txt', 'w').write('changed')"

    result = await Sandbox().run(
        image=IMAGE,
        command=["python", "-c", code],
        mounts=[Mount(work, "/work")],
        limits=Limits(timeout_s=60),
    )

    assert result.exit_code not in (0, None)
    assert (work / "keep.txt").read_text() == "original"


@pytest.mark.docker
async def test_docker_timeout_leaves_no_container_behind() -> None:
    result = await Sandbox().run(
        image=IMAGE, command=["sleep", "60"], mounts=[], limits=Limits(timeout_s=3)
    )
    await asyncio.sleep(1)

    running = subprocess.run(
        ["docker", "ps", "-a", "--filter", f"name={result.name}", "--format", "{{.Names}}"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert result.timed_out
    assert running.strip() == ""
