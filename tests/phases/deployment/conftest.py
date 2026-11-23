"""Shared P6 fixtures: inventories of the three stored showcases (approved P1-P4 inputs)."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from aise.adapters.python import PythonAdapter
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


@pytest.fixture(params=CASES)
def case(request: pytest.FixtureRequest) -> str:
    return str(request.param)
