"""Verification orchestration with a fake sandbox: commands, effective config, teardown."""

import json
from pathlib import Path
from typing import Any

import pytest

from aise.adapters.sandbox import (
    Limits,
    NamedVolume,
    RunResult,
    SandboxError,
    SandboxUnavailableError,
)
from aise.phases.deployment.checks import parse_compose
from aise.phases.deployment.models import CompletedVerification, DeployExecutionError, derive_status
from aise.phases.deployment.render import COMPOSE
from aise.phases.deployment.verify import (
    effective_compose,
    host_simulation_dockerfile,
    sanitize,
    staged_context,
    throwaway_env,
    verify,
)
from tests.phases.deployment.conftest import SOURCES, inventory_of, plan_of, rendered

ID = "sha256:" + "a" * 64


def ok(output: str = "") -> RunResult:
    return RunResult(name="x", exit_code=0, timed_out=False, output=output, duration_s=0.1)


class FakeSandbox:
    def __init__(self, **behaviour: Any) -> None:
        self.calls: list[tuple[str, Any]] = []
        self.behaviour = behaviour

    async def ensure_available(self) -> None:
        if self.behaviour.get("daemon_down"):
            raise SandboxUnavailableError("Docker daemon is not reachable")

    async def compose_available(self) -> bool:
        return not self.behaviour.get("no_compose")

    async def build(
        self,
        context: Path,
        dockerfile: str,
        tag: str,
        timeout_s: float = 900,
        labels: dict[str, str] | None = None,
    ) -> str:
        self.calls.append(("build", dockerfile))
        if self.behaviour.get("build_fails"):
            raise SandboxError("docker build failed: No matching distribution for nope==1")
        return "built"

    async def inspect_image(self, tag: str) -> dict[str, object] | None:
        return {"Id": ID, "Size": 1234, "RepoDigests": ["python@sha256:" + "b" * 64]}

    async def run(
        self,
        image: str,
        command: list[str],
        mounts: list[Any],
        limits: Limits,
        network: bool = False,
        ports: dict[int, int] | None = None,
        env: dict[str, str] | None = None,
        workdir: str | None = None,
        *,
        network_name: str | None = None,
        volumes: list[NamedVolume] | None = None,
        labels: dict[str, str] | None = None,
    ) -> RunResult:
        self.calls.append(
            (
                "run",
                {
                    "command": command,
                    "network": network_name,
                    "env": env,
                    "volumes": volumes,
                    "net": network,
                },
            )
        )
        if command[:2] == ["pip", "freeze"]:
            return ok("flask==3.1.0\n")
        if "-c" in command and command[command.index("-c") + 2 : command.index("-c") + 3] == [
            "ready"
        ]:
            status = self.behaviour.get("ready_status", 200)
            return ok(json.dumps({"path": "/", "status": status, "elapsed": 0.1}))
        if "-c" in command and "probe" in command:
            paths = command[command.index("probe") + 5 :]
            status = self.behaviour.get("probe_status", 200)
            return ok(
                "\n".join(json.dumps({"path": p, "status": status, "body": "ok"}) for p in paths)
            )
        if volumes and volumes[0].target == "/volume":
            return ok(json.dumps({command[-1]: not self.behaviour.get("volume_empty")}))
        if command[:2] == ["sh", "deploy/run.sh"]:
            return ok(self.behaviour.get("cli_output", "usage: todo\n"))
        return ok()

    async def create_network(self, name: str, labels: dict[str, str]) -> None:
        self.calls.append(("create_network", name))

    async def remove_network(self, name: str) -> None:
        self.calls.append(("remove_network", name))

    async def create_volume(self, name: str, labels: dict[str, str]) -> None:
        self.calls.append(("create_volume", name))

    async def remove_volume(self, name: str) -> None:
        self.calls.append(("remove_volume", name))

    async def compose(
        self, project: str, file: Path, arguments: list[str], timeout_s: float
    ) -> RunResult:
        self.calls.append(("compose", arguments))
        if arguments[0] == "up":
            self.effective = json.loads(file.read_text())
            if self.behaviour.get("up_fails"):
                return RunResult(
                    name=project, exit_code=1, timed_out=False, output="boom", duration_s=1
                )
        return ok("logs: Traceback ... RuntimeError: SESSION_SECRET must be set")

    async def remove_labelled(self, label: str) -> None:
        self.calls.append(("remove_labelled", label))


def workspace(tmp_path: Path, case: str) -> Path:
    import shutil

    root = tmp_path / case
    shutil.copytree(SOURCES / case / "src", root / "src")
    shutil.copy(SOURCES / case / "pyproject.toml", root / "pyproject.toml")
    for path, text in rendered(case).items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)
    return root


async def run(tmp_path: Path, case: str, sandbox: FakeSandbox, **kwargs: Any):
    inventory = inventory_of(case)
    with staged_context(workspace(tmp_path, case)) as staged:
        return await verify(
            plan_of(case, inventory),
            inventory.runtime,
            staged,
            sandbox,
            project=case,
            run_id="RUN-ABCD1234",
            **kwargs,
        )


async def test_web_run_passes_and_always_tears_down(tmp_path: Path) -> None:
    sandbox = FakeSandbox()
    result = await run(tmp_path, "library-web", sandbox)
    assert isinstance(result, CompletedVerification) and derive_status(result) == "passed"
    stages = [s.stage for s in result.stages]
    assert stages == [
        "validate",
        "image_build",
        "compose_config",
        "start",
        "readiness",
        "probe",
        "restart",
        "readiness",
        "probe",
        "teardown",
    ]
    assert [p.attempt for p in result.probes] == ["initial", "after_restart"]
    assert result.volume_checks == {"database-data/library.db": True}
    kinds = [c[0] for c in sandbox.calls]
    assert kinds.index("create_network") < kinds.index("remove_network")
    assert (
        "compose",
        ["down", "--volumes", "--remove-orphans", "--timeout", "10"],
    ) in sandbox.calls
    assert result.image is not None and result.image.resolved_packages == ["flask==3.1.0"]


async def test_effective_config_has_no_ports_internal_network_and_throwaway_values(
    tmp_path: Path,
) -> None:
    sandbox = FakeSandbox()
    await run(tmp_path, "group-chat", sandbox)
    service = sandbox.effective["services"]["application-container"]
    assert "ports" not in service and "build" not in service
    assert service["pull_policy"] == "never" and service["read_only"] is True
    assert service["networks"] == ["aise"]
    assert sandbox.effective["networks"]["aise"]["external"] is True
    env = service["environment"]
    assert env["TRANSLATION_API_URL"] == "https://translation-api-url.invalid/"
    assert env["GROUP_CHAT_DATABASE"] == "/data/group_chat.sqlite3"
    assert len(env["SESSION_SECRET"]) >= 24 and "${" not in env["SESSION_SECRET"]
    assert service["labels"]["io.aise.run"] == "RUN-ABCD1234"


async def test_probe_containers_join_only_the_internal_network(tmp_path: Path) -> None:
    sandbox = FakeSandbox()
    await run(tmp_path, "library-web", sandbox)
    probes = [c[1] for c in sandbox.calls if c[0] == "run" and "ready" in c[1]["command"]]
    assert probes and all(p["network"].endswith("-net") for p in probes)
    freeze = next(
        c[1] for c in sandbox.calls if c[0] == "run" and c[1]["command"][:2] == ["pip", "freeze"]
    )
    assert freeze["network"] is None and freeze["net"] is False  # --network none


async def test_failed_readiness_keeps_logs_and_still_tears_down(tmp_path: Path) -> None:
    sandbox = FakeSandbox(ready_status=502)
    result = await run(tmp_path, "group-chat", sandbox)
    assert isinstance(result, CompletedVerification) and derive_status(result) == "failed"
    readiness = next(s for s in result.stages if s.stage == "readiness")
    assert readiness.outcome == "failed" and "SESSION_SECRET" in (readiness.output_tail or "")
    assert result.stages[-1].stage == "teardown"


async def test_failed_probe_status_is_a_failed_run(tmp_path: Path) -> None:
    result = await run(tmp_path, "library-web", FakeSandbox(probe_status=404))
    assert derive_status(result) == "failed"  # type: ignore[arg-type]


async def test_missing_volume_file_fails_the_run(tmp_path: Path) -> None:
    result = await run(tmp_path, "library-web", FakeSandbox(volume_empty=True))
    assert derive_status(result) == "failed"  # type: ignore[arg-type]


async def test_start_failure_is_recorded(tmp_path: Path) -> None:
    sandbox = FakeSandbox(up_fails=True)
    result = await run(tmp_path, "library-web", sandbox)
    assert isinstance(result, CompletedVerification)
    assert [s.stage for s in result.stages][-2:] == ["start", "teardown"]


@pytest.mark.parametrize(
    ("behaviour", "stage"),
    [
        ({"daemon_down": True}, "daemon"),
        ({"no_compose": True}, "tooling"),
        ({"build_fails": True}, "image_build"),
    ],
)
async def test_infrastructure_failures_are_typed_errors(
    tmp_path: Path, behaviour: dict[str, bool], stage: str
) -> None:
    result = await run(tmp_path, "library-web", FakeSandbox(**behaviour))
    assert isinstance(result, DeployExecutionError) and result.stage == stage
    assert result.recovery


async def test_validation_errors_block_execution(tmp_path: Path) -> None:
    sandbox = FakeSandbox()
    result = await run(tmp_path, "library-web", sandbox, validation_errors=["compose-forbidden"])
    assert isinstance(result, CompletedVerification) and derive_status(result) == "failed"
    assert sandbox.calls == []  # nothing built or started


async def test_host_target_runs_fresh_processes_with_one_home_volume(tmp_path: Path) -> None:
    sandbox = FakeSandbox()
    result = await run(tmp_path, "todo-cli", sandbox)
    assert derive_status(result) == "passed"  # type: ignore[arg-type]
    dockerfile = next(c[1] for c in sandbox.calls if c[0] == "build")
    assert dockerfile == host_simulation_dockerfile(inventory_of("todo-cli").runtime)
    runs = [c[1] for c in sandbox.calls if c[0] == "run"]
    assert all(r["net"] is False and r["volumes"][0].target == "/home/app" for r in runs)
    assert ("remove_volume", runs[0]["volumes"][0].name) in sandbox.calls


async def test_cli_oracle_mismatch_fails(tmp_path: Path) -> None:
    from aise.phases.deployment.models import ArtifactSource, CliProbe

    inventory = inventory_of("todo-cli")
    plan = plan_of("todo-cli", inventory)
    plan = plan.model_copy(
        update={
            "probes": [
                CliProbe(
                    id="PRB-1",
                    args=["list"],
                    stdout_contains="Buy milk",
                    sources=[ArtifactSource(ref="REQ-2")],
                )
            ]
        }
    )
    with staged_context(workspace(tmp_path, "todo-cli")) as staged:
        sandbox = FakeSandbox(cli_output="No open tasks\n")
        result = await verify(
            plan, inventory.runtime, staged, sandbox, project="todo", run_id="RUN-1"
        )
    assert derive_status(result) == "failed"  # type: ignore[arg-type]


def test_staging_excludes_local_secrets_and_metadata(tmp_path: Path) -> None:
    root = workspace(tmp_path, "library-web")
    (root / "deploy" / "secrets").mkdir()
    (root / "deploy" / "secrets" / "tls.key").write_text("REAL KEY")
    (root / "deploy" / ".env").write_text("SECRET_KEY=real\n")
    (root / "deploy" / "aise-deploy-report.json").write_text("{}")
    (root / ".env").write_text("x")
    with staged_context(root) as staged:
        found = {p.relative_to(staged).as_posix() for p in staged.rglob("*") if p.is_file()}
    assert "deploy/secrets/tls.key" not in found and "deploy/.env" not in found
    assert "deploy/aise-deploy-report.json" not in found and ".env" not in found
    assert "deploy/Dockerfile" in found and "pyproject.toml" in found


def test_staging_refuses_symlinks(tmp_path: Path) -> None:
    from aise.store import FingerprintError

    root = workspace(tmp_path, "library-web")
    (root / "src" / "evil").symlink_to("/etc")
    with pytest.raises(FingerprintError), staged_context(root):
        pass


def test_sanitize_redacts_strips_and_caps() -> None:
    text = sanitize("token=s3cr3tvalue\x1b[31m red\x00" + "x" * 10_000, ["s3cr3tvalue"])
    assert "s3cr3tvalue" not in text and "\x1b" not in text and len(text) <= 8192


def test_throwaway_env_never_reuses_values() -> None:
    plan = plan_of("group-chat")
    first, second = throwaway_env(plan), throwaway_env(plan)
    assert first["SESSION_SECRET"] != second["SESSION_SECRET"]


def test_effective_compose_ignores_hand_edited_dangerous_fields(tmp_path: Path) -> None:
    document = parse_compose(rendered("library-web")[COMPOSE])
    document["services"]["application-container"]["privileged"] = True
    document["services"]["application-container"]["ports"] = ["0.0.0.0:80:8000"]
    effective = effective_compose(
        document, plan_of("library-web"), "img:t", "net", {"io.aise.run": "R"}, tmp_path, {}
    )
    service = effective["services"]["application-container"]
    assert "privileged" not in service and "ports" not in service
