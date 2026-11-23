"""Shared P6 fixtures: inventories of the three stored showcases (approved P1-P4 inputs)."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from aise.adapters.python import PythonAdapter
from aise.adapters.sandbox import (
    Limits,
    NamedVolume,
    RunResult,
    SandboxError,
    SandboxUnavailableError,
)
from aise.phases.codegen import load_plan, load_runtime
from aise.phases.deployment.inventory import DeploymentInventory, baseline_plan, build_inventory
from aise.phases.deployment.models import (
    AcceptedDeviation,
    DeployInputs,
    DeploymentPlan,
    DeveloperSource,
)
from aise.phases.deployment.render import render_artifacts
from aise.phases.design.model import parse_model
from aise.store import Author, canonical_json_sha256
from aise.store.requirements import parse
from aise.workflow import ConversationEntry

if TYPE_CHECKING:
    from aise.core.types import Completion

SOURCES = Path(__file__).parents[1] / "testing" / "eval" / "sources"
GOLDEN = Path(__file__).parent / "fixtures" / "golden"
CASES = ("todo-cli", "library-web", "group-chat")
DEVELOPER = Author(kind="developer", name="dev")
ZERO = "0" * 64
INPUTS = DeployInputs(
    requirements_sha256=ZERO, design_sha256=ZERO, code_plan_sha256=ZERO, source_sha256=ZERO
)
TLS_ANSWER = "Accept plain HTTP for group-chat; TLS is out of scope for the local demo."


class _Files:
    def __init__(self, root: Path) -> None:
        self.root = root

    def read(self, path: str) -> str:
        return (self.root / path).read_text()


def source_files(case: str) -> dict[str, str]:
    root = SOURCES / case
    return {
        path.relative_to(root).as_posix(): path.read_text() for path in (root / "src").rglob("*.py")
    }


def inventory_of(case: str, inputs: DeployInputs = INPUTS) -> DeploymentInventory:
    root = SOURCES / case
    files = source_files(case)
    workspace = _Files(root)
    return build_inventory(
        parse((root / "requirements.md").read_text()),
        parse_model((root / "design" / "design.json").read_text()),
        load_runtime(workspace),  # type: ignore[arg-type]
        load_plan(workspace),  # type: ignore[arg-type]
        PythonAdapter().deployment_facts(files),
        inputs,
        files,
    )


def tls_conversation() -> list[ConversationEntry]:
    return [
        ConversationEntry(
            role="user",
            content=TLS_ANSWER,
            author=DEVELOPER.name,
            at=datetime(2026, 11, 23, tzinfo=UTC),
        )
    ]


def tls_deviation(conversation: list[ConversationEntry]) -> AcceptedDeviation:
    return AcceptedDeviation(
        rule="tls-not-provided",
        subject="node:ApplicationContainer",
        approval=DeveloperSource(
            entry_index=0,
            entry_sha256=canonical_json_sha256(conversation[0]),
            excerpt="Accept plain HTTP for group-chat",
        ),
        note="Served over plain HTTP; the deployment diagram says HTTPS.",
    )


def plan_of(case: str, inventory: DeploymentInventory | None = None) -> DeploymentPlan:
    inventory = inventory or inventory_of(case)
    plan = baseline_plan(inventory)
    if case == "group-chat":
        plan = plan.model_copy(update={"deviations": [tls_deviation(tls_conversation())]})
    return plan


def rendered(case: str) -> dict[str, str]:
    inventory = inventory_of(case)
    return render_artifacts(
        plan_of(case, inventory), inventory.runtime, inventory.code_plan, PythonAdapter()
    )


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
            return ok(self.behaviour.get("cli_output", "usage: todo\n1 Buy milk\n"))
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
        return ok(
            self.behaviour.get(
                "logs", "logs: Traceback ... RuntimeError: SESSION_SECRET must be set"
            )
        )

    async def remove_labelled(self, label: str) -> None:
        self.calls.append(("remove_labelled", label))


@pytest.fixture(params=CASES)
def case(request: pytest.FixtureRequest) -> str:
    return str(request.param)


# --- real workflow with approved stored inputs ---------------------------------------------


def reply(payload: object) -> "Completion":
    from aise.core import Message
    from aise.core.types import Completion

    content = payload if isinstance(payload, str) else json.dumps(payload)
    return Completion(message=Message(role="assistant", content=content), model="scripted/test")


def approved_workflow(
    tmp_path: Path,
    case: str,
    script: list[Any],
    sandbox: Any | None = None,
    agents: dict[Any, Any] | None = None,
) -> tuple[Any, Any, Any]:
    """A real workspace + workflow whose phases P1-P5 are approved; P6 is the real agent."""
    from aise.core import AgentRunner
    from aise.core.testing import ScriptedLLM
    from aise.phases.deployment import DeploymentAgent
    from aise.store import ArtifactKind, FileChange, Workspace
    from aise.web.standin import stand_in_agents
    from aise.workflow import Phase, Status, Workflow
    from aise.workflow.conversation import Conversations
    from aise.workflow.state import load_state, persist

    root = SOURCES / case
    adapter = PythonAdapter()
    workspace = Workspace.create(
        tmp_path / case,
        name=case,
        description="NEVER SHOWN TO P6 AGENTS",
        extractors={ArtifactKind.CODE: adapter, ArtifactKind.TEST: adapter},
    )
    files = {"requirements.md": (root / "requirements.md").read_text()}
    files["pyproject.toml"] = (root / "pyproject.toml").read_text()
    for path in sorted([*(root / "design").glob("*"), *(root / "src").rglob("*")]):
        if path.is_file() and "__pycache__" not in path.parts:
            files[path.relative_to(root).as_posix()] = path.read_text()
    workspace.save(
        [FileChange(path=p, content=t) for p, t in sorted(files.items())],
        DEVELOPER,
        "approved inputs",
    )
    state = load_state(workspace)
    head = workspace.history(limit=1)[0].sha
    for phase in (Phase.REQUIREMENTS, Phase.DESIGN, Phase.CODE, Phase.TESTS):
        state.phases[phase].status = Status.APPROVED
        state.phases[phase].approved_sha = head
        state.phases[phase].approved_by = DEVELOPER.name
    state.last_seen_sha = head
    persist(workspace, state, Conversations(workspace), DEVELOPER, "approve stored inputs")
    llm = ScriptedLLM(script)
    sandbox = sandbox or FakeSandbox()
    phase_agents = stand_in_agents()
    phase_agents[Phase.DEPLOYMENT] = DeploymentAgent(sandbox)
    phase_agents.update(agents or {})
    workflow = Workflow.open(
        workspace.root, phase_agents, runner=AgentRunner(llm), adapter=adapter, developer=DEVELOPER
    )
    return workflow, llm, sandbox
