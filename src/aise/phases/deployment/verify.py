"""Deployment verification in the Docker sandbox (no model, nothing runs on the host).

Compose targets: build the exact `deploy/Dockerfile` from an isolated staged context, derive an
effective smoke config in trusted Python (built image, no published ports, an internal network,
forced hardening, throwaway secrets), start it, wait for readiness, probe, restart, probe again,
check the data volume, and always tear down. Host targets: install with `deploy/install.sh` in a
host-simulation image, then run each CLI probe as a fresh process sharing one HOME volume.
"""

import contextlib
import datetime as dt
import json
import re
import secrets as token
import tempfile
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol

from aise.adapters import ProjectSpec
from aise.adapters.sandbox import (
    Limits,
    NamedVolume,
    RunResult,
    SandboxError,
    SandboxUnavailableError,
)
from aise.phases.deployment.checks import parse_compose
from aise.phases.deployment.models import (
    BuiltImage,
    CliProbe,
    CompletedVerification,
    ComposeTarget,
    DeployExecutionError,
    DeploymentPlan,
    ErrorStage,
    HostTarget,
    HttpProbe,
    ProbeResult,
    Stage,
    StageOutcome,
    StageResult,
)
from aise.phases.deployment.probe import PROBE_SCRIPT, VOLUME_CHECK_SCRIPT
from aise.phases.deployment.render import (
    COMPOSE,
    DOCKERFILE,
    HARDENING,
    METADATA_FILES,
    SECRETS_DIR,
)
from aise.store import file_set_sha256, read_regular, read_tree
from aise.store.paths import is_local_secret

BUILD_TIMEOUT_S = 900
INSTALL_TIMEOUT_S = 600
READINESS_S = 60
SMOKE_TIMEOUT_S = 180
CLI_PROBE_TIMEOUT_S = 30
TAIL = 8_192
EXCERPT = 512
RUN_LABEL = "io.aise.run"
PROJECT_LABEL = "io.aise.deploy-project"
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


class DeploySandbox(Protocol):
    """What verification needs from the sandbox (tests substitute a fake)."""

    async def ensure_available(self) -> None: ...
    async def compose_available(self) -> bool: ...
    async def build(
        self,
        context: Path,
        dockerfile: str,
        tag: str,
        timeout_s: float = 900,
        labels: dict[str, str] | None = None,
    ) -> str: ...
    async def inspect_image(self, tag: str) -> dict[str, object] | None: ...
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
    ) -> RunResult: ...
    async def create_network(self, name: str, labels: dict[str, str]) -> None: ...
    async def remove_network(self, name: str) -> None: ...
    async def create_volume(self, name: str, labels: dict[str, str]) -> None: ...
    async def remove_volume(self, name: str) -> None: ...
    async def compose(
        self, project: str, file: Path, arguments: list[str], timeout_s: float
    ) -> RunResult: ...
    async def remove_labelled(self, label: str) -> None: ...


Clock = Callable[[], dt.datetime]
Attempt = Literal["initial", "after_restart"]
ProbeOutcome = Literal["passed", "failed", "timeout", "error"]


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


# --- staging ---------------------------------------------------------------------------


def deployment_files(root: Path) -> dict[str, bytes]:
    """`deploy/**` bytes without metadata and developer-local secrets (symlinks refused)."""
    return {
        path: data
        for path, data in read_tree(root, "deploy").items()
        if path not in METADATA_FILES
        and not is_local_secret(path)
        and not path.endswith(".gitkeep")
    }


def artefacts_sha256(files: Mapping[str, bytes]) -> str:
    return file_set_sha256(dict(files))


@contextlib.contextmanager
def staged_context(root: Path, files: Mapping[str, bytes] | None = None) -> Iterator[Path]:
    """An isolated copy of `pyproject.toml`, `src/**` and the deployment files."""
    snapshot = {"pyproject.toml": read_regular(root, "pyproject.toml"), **read_tree(root, "src")}
    snapshot.update(dict(files) if files is not None else deployment_files(root))
    with tempfile.TemporaryDirectory(prefix="aise-deploy-") as directory:
        target_root = Path(directory)
        for path, content in snapshot.items():
            target = target_root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        yield target_root


# --- sanitising ------------------------------------------------------------------------


def sanitize(text: str, secret_values: list[str] | tuple[str, ...] = (), limit: int = TAIL) -> str:
    for value in secret_values:
        if value:
            text = text.replace(value, "[redacted]")
    text = _CONTROL.sub("", text.replace("\r\n", "\n"))
    return text[-limit:]


# --- throwaway secrets -------------------------------------------------------------------


def throwaway_tls(directory: Path, certificate: str, key: str) -> None:
    """A per-run self-signed certificate for localhost; never persisted beyond the run."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    private = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    now = _now()
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(private.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
        .sign(private, hashes.SHA256())
    )
    (directory / certificate).write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (directory / key).write_bytes(
        private.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    for path in (directory / certificate, directory / key):
        path.chmod(0o644)  # readable by the container's non-root user; the dir is private


def throwaway_env(plan: DeploymentPlan) -> dict[str, str]:
    values: dict[str, str] = {}
    for target in plan.targets:
        for binding in target.env:
            if binding.kind == "secret":
                values[binding.name] = token.token_urlsafe(24)
            elif binding.kind == "url":
                values[binding.name] = f"https://{binding.name.lower().replace('_', '-')}.invalid/"
            elif binding.value is not None:
                values[binding.name] = binding.value
    return values


# --- the verification run ----------------------------------------------------------------


@dataclass
class _Recorder:
    clock: Clock
    secrets: list[str] = field(default_factory=list)
    stages: list[StageResult] = field(default_factory=list)
    probes: list[ProbeResult] = field(default_factory=list)

    def stage(
        self,
        stage: Stage,
        outcome: StageOutcome,
        started: dt.datetime,
        detail: str,
        output: str | None = None,
    ) -> None:
        duration = max((self.clock() - started).total_seconds(), 0.0)
        self.stages.append(
            StageResult(
                stage=stage,
                outcome=outcome,
                started_at=started,
                duration_s=duration,
                detail=sanitize(detail, self.secrets, 500) or stage,
                output_tail=sanitize(output, self.secrets) if output else None,
            )
        )


async def verify(
    plan: DeploymentPlan,
    runtime: ProjectSpec,
    staged: Path,
    sandbox: DeploySandbox,
    *,
    project: str,
    run_id: str,
    validation_errors: list[str] | None = None,
    clock: Clock = _now,
) -> CompletedVerification | DeployExecutionError:
    """Verify the staged deployment; never raises for infrastructure problems."""
    recorder = _Recorder(clock=clock)
    started = clock()
    if validation_errors:
        recorder.stage(
            "validate",
            "failed",
            started,
            "Deployment files failed the checks; nothing was built or executed: "
            + ", ".join(sorted(set(validation_errors))),
        )
        recorder.stage("teardown", "skipped", clock(), "nothing was started")
        return CompletedVerification(stages=recorder.stages)
    recorder.stage("validate", "passed", started, "plan and files passed every check")
    try:
        await sandbox.ensure_available()
    except SandboxUnavailableError as exc:
        return _execution_error("daemon", exc, "Start Docker Desktop, then click Verify.")
    application = plan.application()
    if isinstance(application, ComposeTarget) and not await sandbox.compose_available():
        return DeployExecutionError(
            stage="tooling",
            error_type="ComposeUnavailable",
            message="The docker compose plugin is not available.",
            recovery="Install Docker Desktop (includes compose) or the docker-compose-plugin.",
        )
    slug = _docker_slug(project)
    labels = {RUN_LABEL: run_id, PROJECT_LABEL: slug}
    with contextlib.suppress(SandboxError):
        await sandbox.remove_labelled(f"{PROJECT_LABEL}={slug}")
    if isinstance(application, HostTarget):
        return await _verify_host(plan, runtime, staged, sandbox, slug, run_id, labels, recorder)
    return await _verify_compose(
        plan, application, runtime, staged, sandbox, slug, run_id, labels, recorder
    )


async def _verify_compose(
    plan: DeploymentPlan,
    application: ComposeTarget,
    runtime: ProjectSpec,
    staged: Path,
    sandbox: DeploySandbox,
    slug: str,
    run_id: str,
    labels: dict[str, str],
    recorder: _Recorder,
) -> CompletedVerification | DeployExecutionError:
    clock = recorder.clock
    tag = f"aise-deploy/{slug}:{run_id.lower()}"
    dockerfile = (staged / DOCKERFILE).read_text()
    started = clock()
    try:
        output = await sandbox.build(staged, dockerfile, tag, BUILD_TIMEOUT_S, labels)
    except SandboxError as exc:
        return _execution_error(
            "image_build", exc, "Read the build output; fix the dependency or plan."
        )
    recorder.stage("image_build", "passed", started, f"built {tag}", output)
    image = await _built_image(sandbox, tag, runtime)

    project = f"aise-smoke-{slug}-{run_id.lower()}"[:63]
    network = f"{project}-net"
    env_values = throwaway_env(plan)
    recorder.secrets += [v for v in env_values.values() if v]
    with tempfile.TemporaryDirectory(prefix="aise-smoke-") as directory:
        temp = Path(directory)
        secrets_dir = temp / "secrets"
        secrets_dir.mkdir()
        _write_secret_files(plan, secrets_dir)
        started = clock()
        try:
            document = parse_compose((staged / COMPOSE).read_text())
            effective = effective_compose(
                document, plan, tag, network, labels, secrets_dir, env_values
            )
        except (ValueError, KeyError) as exc:
            return _execution_error(
                "compose_config", exc, "Re-render the compose file from the plan."
            )
        compose_file = temp / "effective-compose.json"
        compose_file.write_text(json.dumps(effective, indent=2, sort_keys=True))
        recorder.stage("compose_config", "passed", started, "effective smoke config derived")
        try:
            await sandbox.create_network(network, labels)
        except SandboxError as exc:
            return _execution_error("start", exc, "Check Docker networking, then verify again.")
        try:
            checks = await _run_compose(
                plan, application, sandbox, project, compose_file, network, recorder, runtime
            )
        finally:
            started = clock()
            down = await sandbox.compose(
                project,
                compose_file,
                ["down", "--volumes", "--remove-orphans", "--timeout", "10"],
                120,
            )
            await sandbox.remove_network(network)
            with contextlib.suppress(SandboxError):
                await sandbox.remove_labelled(f"{RUN_LABEL}={run_id}")
            recorder.stage(
                "teardown",
                "passed" if down.exit_code == 0 else "error",
                started,
                "containers, volumes and network removed"
                if down.exit_code == 0
                else "teardown reported a problem",
                None if down.exit_code == 0 else down.output,
            )
    return _completed(recorder, image, checks)  # built after teardown so it is recorded


async def _run_compose(
    plan: DeploymentPlan,
    application: ComposeTarget,
    sandbox: DeploySandbox,
    project: str,
    compose_file: Path,
    network: str,
    recorder: _Recorder,
    runtime: ProjectSpec,
) -> dict[str, bool]:
    """Start, wait, probe, restart, probe again; returns the volume checks (stages recorded)."""
    clock = recorder.clock
    deadline = clock() + dt.timedelta(seconds=SMOKE_TIMEOUT_S)
    started = clock()
    up = await sandbox.compose(
        project, compose_file, ["up", "--detach", "--no-build", "--pull", "never"], 300
    )
    if up.exit_code != 0:
        recorder.stage(
            "start",
            "timeout" if up.timed_out else "failed",
            started,
            "the services did not start",
            up.output,
        )
        return {}
    recorder.stage("start", "passed", started, "services started on an internal network")
    probes = [p for p in plan.probes if isinstance(p, HttpProbe)]
    scheme = application.protocol or "http"
    probe_image = f"python:{runtime.python}-slim"
    service = application.service
    port = application.port or 80

    async def ready() -> bool:
        started = clock()
        result = await _probe_container(
            sandbox,
            probe_image,
            network,
            ["ready", scheme, service, str(port), str(READINESS_S), probes[0].path],
        )
        lines = _json_lines(result.output)
        ok = bool(lines) and "status" in lines[0] and int(lines[0]["status"]) < 500
        if not ok:
            logs = await sandbox.compose(
                project, compose_file, ["logs", "--no-color", "--tail", "200"], 60
            )
            recorder.stage(
                "readiness",
                "timeout" if result.timed_out or not lines else "failed",
                started,
                f"{scheme}://{service}:{port}{probes[0].path} did not answer below 500: "
                + (str(lines[0].get("error") or lines[0].get("status")) if lines else "no answer"),
                logs.output,
            )
        else:
            recorder.stage(
                "readiness", "passed", started, f"{probes[0].path} answered {lines[0]['status']}"
            )
        return ok

    async def run_probes(attempt: Attempt, selected: list[HttpProbe]) -> bool:
        started = clock()
        result = await _probe_container(
            sandbox,
            probe_image,
            network,
            ["probe", scheme, service, str(port), "0", *[p.path for p in selected]],
        )
        lines = {line.get("path"): line for line in _json_lines(result.output)}
        passed = True
        for probe in selected:
            line = lines.get(probe.path)
            status = int(line["status"]) if line and "status" in line else None
            ok = status is not None and status in probe.expect_status
            passed = passed and ok
            http_outcome: ProbeOutcome = (
                "passed" if ok else ("error" if status is None else "failed")
            )
            recorder.probes.append(
                ProbeResult(
                    probe_id=probe.id,
                    attempt=attempt,
                    outcome=http_outcome,
                    status_code=status,
                    elapsed_s=float(line.get("elapsed", 0)) if line else 0.0,
                    observed=sanitize(
                        str(line.get("body") or line.get("error") or "") if line else "no answer",
                        recorder.secrets,
                        EXCERPT,
                    ),
                )
            )
        recorder.stage(
            "probe",
            "passed" if passed else "failed",
            started,
            f"{attempt}: {_passed(recorder, attempt)}/{len(selected)} probes passed",
        )
        return passed

    if not await ready() or not await run_probes("initial", probes):
        return {}
    if clock() > deadline:
        recorder.stage("restart", "timeout", clock(), "smoke budget exhausted before restart")
        return {}
    started = clock()
    restart = await sandbox.compose(project, compose_file, ["restart", service], 120)
    if restart.exit_code != 0:
        recorder.stage("restart", "failed", started, "restart failed", restart.output)
        return {}
    recorder.stage("restart", "passed", started, f"{service} restarted")
    if not await ready():
        return {}
    await run_probes("after_restart", [p for p in probes if p.repeat_after_restart])
    return await _check_volumes(sandbox, application, project, probe_image, recorder)


async def _check_volumes(
    sandbox: DeploySandbox,
    application: ComposeTarget,
    project: str,
    image: str,
    recorder: _Recorder,
) -> dict[str, bool]:
    checks: dict[str, bool] = {}
    for volume in application.volumes:
        if volume.expect_file is None:
            continue
        result = await sandbox.run(
            image,
            ["python", "-c", VOLUME_CHECK_SCRIPT, volume.expect_file],
            [],
            Limits(timeout_s=60),
            volumes=[
                NamedVolume(name=f"{project}_{volume.name}", target="/volume", read_only=True)
            ],
        )
        lines = _json_lines(result.output)
        checks[f"{volume.name}/{volume.expect_file}"] = bool(
            lines and lines[0].get(volume.expect_file) is True
        )
    return checks


async def _verify_host(
    plan: DeploymentPlan,
    runtime: ProjectSpec,
    staged: Path,
    sandbox: DeploySandbox,
    slug: str,
    run_id: str,
    labels: dict[str, str],
    recorder: _Recorder,
) -> CompletedVerification | DeployExecutionError:
    clock = recorder.clock
    tag = f"aise-hostsim/{slug}:{run_id.lower()}"
    started = clock()
    try:
        output = await sandbox.build(
            staged, host_simulation_dockerfile(runtime), tag, INSTALL_TIMEOUT_S, labels
        )
    except SandboxError as exc:
        return _execution_error("host_install", exc, "Read the install output; fix dependencies.")
    recorder.stage("host_install", "passed", started, "deploy/install.sh succeeded", output)
    home = f"aise-home-{slug}-{run_id.lower()}"[:63]
    env_values = throwaway_env(plan)
    recorder.secrets += [v for v in env_values.values() if v]
    await sandbox.create_volume(home, labels)
    try:
        started = clock()
        passed = True
        for probe in [p for p in plan.probes if isinstance(p, CliProbe)]:
            result = await sandbox.run(
                tag,
                ["sh", "deploy/run.sh", *probe.args],
                [],
                Limits(timeout_s=CLI_PROBE_TIMEOUT_S),
                env=env_values,
                workdir="/project",
                volumes=[NamedVolume(name=home, target="/home/app")],
                labels=labels,
            )
            ok_exit = result.exit_code == probe.expect_exit
            ok_out = probe.stdout_contains is None or probe.stdout_contains in result.output
            outcome: ProbeOutcome = (
                "timeout" if result.timed_out else ("passed" if ok_exit and ok_out else "failed")
            )
            passed = passed and outcome == "passed"
            recorder.probes.append(
                ProbeResult(
                    probe_id=probe.id,
                    attempt="initial",
                    outcome=outcome,
                    exit_code=result.exit_code,
                    elapsed_s=result.duration_s,
                    observed=sanitize(result.output, recorder.secrets, EXCERPT),
                )
            )
        recorder.stage(
            "probe",
            "passed" if passed else "failed",
            started,
            "fresh-process CLI probes sharing one HOME volume",
        )
    finally:
        started = clock()
        await sandbox.remove_volume(home)
        with contextlib.suppress(SandboxError):
            await sandbox.remove_labelled(f"{RUN_LABEL}={run_id}")
        recorder.stage("teardown", "passed", started, "probe containers and HOME volume removed")
    return CompletedVerification(stages=recorder.stages, probes=recorder.probes)


def host_simulation_dockerfile(runtime: ProjectSpec) -> str:
    """Trusted, non-deliverable image simulating the user's machine for the host target."""
    return (
        "\n".join(
            [
                f"FROM python:{runtime.python}-slim",
                'RUN ["useradd", "--create-home", "--uid", "1000", "app"]',
                "COPY --chown=app:app . /project",
                "USER app",
                "WORKDIR /project",
                'RUN ["sh", "deploy/install.sh"]',
            ]
        )
        + "\n"
    )


def effective_compose(
    document: Mapping[str, Any],
    plan: DeploymentPlan,
    tag: str,
    network: str,
    labels: dict[str, str],
    secrets_dir: Path,
    env_values: Mapping[str, str],
) -> dict[str, Any]:
    """The only compose config that runs: derived from the checked file in trusted Python."""
    services: dict[str, Any] = {}
    targets = {t.service: t for t in plan.targets if isinstance(t, ComposeTarget)}
    for name, service in document["services"].items():
        target = targets[name]
        effective: dict[str, Any] = {}
        if target.role == "application":
            effective["image"] = tag
            effective["pull_policy"] = "never"
        else:
            effective["image"] = target.catalog_image
        effective["environment"] = {b.name: env_values.get(b.name, "") for b in target.env}
        if target.volumes:
            effective["volumes"] = [f"{v.name}:{v.mount_path}" for v in target.volumes]
        if target.secrets:
            effective["secrets"] = [
                {"source": s.name, "target": s.target.removeprefix(SECRETS_DIR)}
                for s in target.secrets
            ]
        effective.update(HARDENING)
        effective["tmpfs"] = list(service.get("tmpfs") or ["/tmp"])
        if "/tmp" not in effective["tmpfs"]:
            effective["tmpfs"].append("/tmp")
        if isinstance(service.get("healthcheck"), dict):
            effective["healthcheck"] = service["healthcheck"]
        if target.depends_on:
            effective["depends_on"] = {
                dependency: {"condition": "service_healthy"} for dependency in target.depends_on
            }
        effective["labels"] = dict(labels)
        effective["networks"] = ["aise"]
        services[name] = effective
    result: dict[str, Any] = {
        "services": services,
        "networks": {"aise": {"name": network, "external": True}},
    }
    volumes = {v.name: {"labels": dict(labels)} for t in targets.values() for v in t.volumes}
    if volumes:
        result["volumes"] = volumes
    secret_files = {
        s.name: {"file": str(secrets_dir / s.target.removeprefix(SECRETS_DIR))}
        for t in targets.values()
        for s in t.secrets
    }
    if secret_files:
        result["secrets"] = secret_files
    return result


def _write_secret_files(plan: DeploymentPlan, directory: Path) -> None:
    for target in plan.targets:
        if not isinstance(target, ComposeTarget):
            continue
        certificate = next((s for s in target.secrets if s.kind == "tls_certificate"), None)
        key = next((s for s in target.secrets if s.kind == "tls_key"), None)
        if certificate is not None and key is not None:
            throwaway_tls(
                directory,
                certificate.target.removeprefix(SECRETS_DIR),
                key.target.removeprefix(SECRETS_DIR),
            )
        for secret in target.secrets:
            path = directory / secret.target.removeprefix(SECRETS_DIR)
            if not path.exists():
                path.write_text(token.token_urlsafe(24))
                path.chmod(0o644)


async def _probe_container(
    sandbox: DeploySandbox, image: str, network: str, arguments: list[str]
) -> RunResult:
    return await sandbox.run(
        image,
        ["python", "-c", PROBE_SCRIPT, *arguments],
        [],
        Limits(timeout_s=READINESS_S + 30),
        network_name=network,
    )


async def _built_image(sandbox: DeploySandbox, tag: str, runtime: ProjectSpec) -> BuiltImage | None:
    details = await sandbox.inspect_image(tag)
    if details is None:
        return None
    base = f"python:{runtime.python}-slim"
    base_details = await sandbox.inspect_image(base)
    digests = base_details.get("RepoDigests") if base_details else None
    frozen = await sandbox.run(tag, ["pip", "freeze"], [], Limits(timeout_s=60))
    packages = [line.strip() for line in frozen.output.splitlines() if "==" in line][:300]
    image_id = str(details.get("Id", ""))
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image_id):
        return None
    size = details.get("Size")
    return BuiltImage(
        tag=tag,
        image_id=image_id,
        base_image=base,
        base_digest=str(digests[0]) if isinstance(digests, list) and digests else None,
        size_bytes=size if isinstance(size, int) else 0,
        resolved_packages=packages,
    )


def _passed(recorder: _Recorder, attempt: Attempt) -> int:
    return sum(1 for p in recorder.probes if p.attempt == attempt and p.outcome == "passed")


def _completed(
    recorder: _Recorder, image: BuiltImage | None, volume_checks: dict[str, bool] | None = None
) -> CompletedVerification:
    return CompletedVerification(
        stages=recorder.stages,
        probes=recorder.probes,
        image=image,
        volume_checks=volume_checks or {},
    )


def _execution_error(stage: ErrorStage, exc: BaseException, recovery: str) -> DeployExecutionError:
    return DeployExecutionError(
        stage=stage,
        error_type=type(exc).__name__,
        message=sanitize(str(exc), (), 500) or type(exc).__name__,
        recovery=recovery,
    )


def _json_lines(output: str) -> list[dict[str, Any]]:
    lines = []
    for line in output.splitlines():
        line = line.strip()
        if line.startswith("{"):
            with contextlib.suppress(json.JSONDecodeError):
                value = json.loads(line)
                if isinstance(value, dict):
                    lines.append(value)
    return lines


def _docker_slug(name: str) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return (text or "project")[:40]


def new_run_id() -> str:
    return "RUN-" + token.token_hex(4).upper()
