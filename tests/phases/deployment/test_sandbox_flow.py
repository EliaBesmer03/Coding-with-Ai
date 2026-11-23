"""Real Docker verification of the showcase shapes and injected deployment defects (AC 9-11, 23).

Run with `uv run pytest -m docker tests/phases/deployment/test_sandbox_flow.py`.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

from aise.adapters.python import PythonAdapter
from aise.adapters.sandbox import Limits, Sandbox
from aise.phases.deployment.checks import check_artifacts
from aise.phases.deployment.models import (
    ArtifactSource,
    CliProbe,
    CompletedVerification,
    ComposeTarget,
    DeploymentPlan,
    EnvBinding,
    derive_status,
)
from aise.phases.deployment.render import COMPOSE, render_artifacts
from aise.phases.deployment.verify import RUN_LABEL, new_run_id, staged_context, verify
from tests.phases.deployment.conftest import SOURCES, inventory_of, plan_of

pytestmark = pytest.mark.docker
REQ1 = [ArtifactSource(ref="REQ-1")]
REQ2 = [ArtifactSource(ref="REQ-2")]
CONNECT = "import socket; socket.create_connection(('1.1.1.1', 443), timeout=5)"


def _workspace(tmp_path: Path, case: str, files: dict[str, str]) -> Path:
    root = tmp_path / case
    shutil.copytree(SOURCES / case / "src", root / "src")
    shutil.copy(SOURCES / case / "pyproject.toml", root / "pyproject.toml")
    for path, text in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)
    return root


async def _verify(tmp_path: Path, case: str, plan: DeploymentPlan, runtime=None):  # type: ignore[no-untyped-def]
    inventory = inventory_of(case)
    runtime = runtime or inventory.runtime
    files = render_artifacts(plan, runtime, inventory.code_plan, PythonAdapter())
    with staged_context(_workspace(tmp_path, case, files)) as staged:
        return await verify(
            plan, runtime, staged, Sandbox(), project=f"test-{case}", run_id=new_run_id()
        )


def _no_leftovers() -> None:
    for kind in (["ps", "-aq"], ["volume", "ls", "-q"], ["network", "ls", "-q"]):
        listed = subprocess.run(
            ["docker", *kind, "--filter", f"label={RUN_LABEL}"],
            capture_output=True,
            text=True,
            check=True,
        )
        assert listed.stdout.strip() == "", kind


def _stage(result: object, name: str) -> str:
    assert isinstance(result, CompletedVerification)
    return next(s.outcome for s in result.stages if s.stage == name)


async def test_cli_host_target_proves_persistence_across_processes(tmp_path: Path) -> None:
    plan = plan_of("todo-cli")
    plan = plan.model_copy(
        update={
            "probes": [
                *plan.probes,
                CliProbe(id="PRB-2", args=["add", "Buy milk"], stdout_contains="1", sources=REQ1),
                CliProbe(id="PRB-3", args=["list"], stdout_contains="Buy milk", sources=REQ2),
            ]
        }
    )
    result = await _verify(tmp_path, "todo-cli", plan)
    assert derive_status(result) == "passed", result  # type: ignore[arg-type]
    _no_leftovers()


async def test_https_web_target_with_volume_and_restart(tmp_path: Path) -> None:
    result = await _verify(tmp_path, "library-web", plan_of("library-web"))
    assert derive_status(result) == "passed", result  # type: ignore[arg-type]
    assert isinstance(result, CompletedVerification)
    assert result.volume_checks == {"database-data/library.db": True}
    assert {p.attempt for p in result.probes} == {"initial", "after_restart"}
    _no_leftovers()


async def test_web_target_with_external_api_and_accepted_deviation(tmp_path: Path) -> None:
    result = await _verify(tmp_path, "group-chat", plan_of("group-chat"))
    assert derive_status(result) == "passed", result  # type: ignore[arg-type]
    _no_leftovers()


async def test_internal_network_has_no_internet_egress() -> None:
    sandbox = Sandbox()
    name = "aise-egress-test-net"
    await sandbox.create_network(name, {RUN_LABEL: "egress-test"})
    try:
        result = await sandbox.run(
            "python:3.12-slim",
            ["python", "-c", CONNECT],
            [],
            Limits(timeout_s=60),
            network_name=name,
        )
    finally:
        await sandbox.remove_network(name)
    assert result.exit_code != 0 and ("unreachable" in result.output or "Error" in result.output)


# --- injected deployment defects (AC 23) ---------------------------------------------------


def test_defect_wrong_published_port_is_caught_by_checks() -> None:
    inventory = inventory_of("library-web")
    plan = plan_of("library-web", inventory)
    files = render_artifacts(plan, inventory.runtime, inventory.code_plan, PythonAdapter())
    edited = dict(files)
    edited[COMPOSE] = files[COMPOSE].replace("127.0.0.1:8000:8000", "127.0.0.1:8080:8000")
    rules = [f.rule for f in check_artifacts(plan, inventory, edited, files)]
    assert "compose-ports" in rules


def _without_env(plan: DeploymentPlan, name: str) -> DeploymentPlan:
    app = plan.application()
    assert isinstance(app, ComposeTarget)
    app = app.model_copy(update={"env": [b for b in app.env if b.name != name]})
    return plan.model_copy(update={"targets": [app, *plan.targets[1:]]})


async def test_defect_missing_required_env_fails_at_readiness(tmp_path: Path) -> None:
    plan = _without_env(plan_of("group-chat"), "SESSION_SECRET")
    result = await _verify(tmp_path, "group-chat", plan)
    assert derive_status(result) in ("failed", "timeout")  # type: ignore[arg-type]
    assert _stage(result, "readiness") in ("failed", "timeout")
    readiness = next(s for s in result.stages if s.stage == "readiness")  # type: ignore[union-attr]
    assert "SESSION_SECRET" in (readiness.output_tail or "")
    _no_leftovers()


async def test_defect_broken_entrypoint_module_fails(tmp_path: Path) -> None:
    runtime = inventory_of("group-chat").runtime.model_copy(
        update={"entrypoint": ["python", "-m", "group_chat_typo"]}
    )
    result = await _verify(tmp_path, "group-chat", plan_of("group-chat"), runtime)
    assert derive_status(result) in ("failed", "timeout")  # type: ignore[arg-type]
    readiness = next(s for s in result.stages if s.stage == "readiness")  # type: ignore[union-attr]
    assert "No module named group_chat_typo" in (readiness.output_tail or "")
    _no_leftovers()


async def test_defect_unwritable_data_path_fails(tmp_path: Path) -> None:
    plan = plan_of("library-web")
    app = plan.application()
    assert isinstance(app, ComposeTarget)
    unwritable = EnvBinding(
        name="DATABASE_URL",
        kind="config",
        required=False,
        value="sqlite:////srv/x/library.db",
        origin="code_observed",
        reason="injected defect",
        sources=[ArtifactSource(ref="component:Database")],
    )
    plan = plan.model_copy(
        update={"targets": [app.model_copy(update={"env": [*app.env, unwritable]})]}
    )
    result = await _verify(tmp_path, "library-web", plan)
    assert derive_status(result) in ("failed", "timeout")  # type: ignore[arg-type]
    readiness = next(s for s in result.stages if s.stage == "readiness")  # type: ignore[union-attr]
    assert "Read-only file system" in (readiness.output_tail or "")
    _no_leftovers()
