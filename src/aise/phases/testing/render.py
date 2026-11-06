"""Deterministic P5 JSON/Markdown artefacts and bounded loaders."""

import json
from collections.abc import Callable
from typing import ClassVar

from pydantic import BaseModel, ValidationError

from aise.phases.testing.models import (
    DefectProof,
    MutationReport,
    RunSequence,
    TestPlan,
)
from aise.store import Workspace

PLAN_FILE = "tests/aise-plan.json"
REPORT_FILE = "tests/aise-report.json"
MUTATION_FILE = "tests/aise-mutation-report.json"
DEFECT_PROOF_FILE = "tests/aise-defect-proof.json"
MAX_ARTIFACT_BYTES = 5 * 1024 * 1024


class TestingArtifactError(ValueError):
    """A persisted P5 artefact is missing, unsafe or fails its public contract."""

    __test__: ClassVar[bool] = False


def render_plan(plan: TestPlan) -> str:
    return _json(plan)


def render_run(sequence: RunSequence) -> str:
    return _json(sequence)


def render_mutations(report: MutationReport) -> str:
    return _json(report)


def render_defect_proof(proof: DefectProof) -> str:
    return _json(proof)


def render_acceptance(plan: TestPlan) -> str:
    """Render reviewable manual and automated scenarios without changing their source data."""
    lines = [f"# Test acceptance · {plan.package}"]
    for scenario in sorted(plan.scenarios, key=lambda item: item.id):
        mode = "automated" if scenario.automated else "manual"
        lines += [
            "",
            f"## {scenario.id} · {scenario.title}",
            "",
            f"- Level: `{scenario.level}`",
            f"- Mode: `{mode}`",
            f"- Target: `{scenario.target_file}`",
            f"- Action: {scenario.action}",
            f"- Expected: {scenario.oracle.expected}",
        ]
        if scenario.manual_reason is not None:
            lines.append(f"- Manual reason: {scenario.manual_reason}")
    return "\n".join(lines) + "\n"


def load_test_plan(workspace: Workspace) -> TestPlan:
    return _load(workspace, PLAN_FILE, TestPlan.model_validate_json)


def load_run_sequence(workspace: Workspace) -> RunSequence:
    return _load(workspace, REPORT_FILE, RunSequence.model_validate_json)


def load_mutation_report(workspace: Workspace) -> MutationReport:
    return _load(workspace, MUTATION_FILE, MutationReport.model_validate_json)


def load_defect_proof(workspace: Workspace) -> DefectProof:
    return _load(workspace, DEFECT_PROOF_FILE, DefectProof.model_validate_json)


def _json(model: BaseModel) -> str:
    return (
        json.dumps(
            model.model_dump(mode="json"),
            sort_keys=True,
            ensure_ascii=False,
            indent=2,
        )
        + "\n"
    )


def _load[ModelT: BaseModel](
    workspace: Workspace, path: str, validator: Callable[[str], ModelT]
) -> ModelT:
    target = workspace.root / path
    try:
        raw = target.read_bytes()
    except OSError as exc:
        raise TestingArtifactError(f"{path} is missing or unreadable") from exc
    if len(raw) > MAX_ARTIFACT_BYTES:
        raise TestingArtifactError(f"{path} is larger than 5 MB; refusing to load it")
    try:
        text = raw.decode("utf-8")
        return validator(text)
    except (UnicodeDecodeError, ValidationError, ValueError) as exc:
        raise TestingArtifactError(f"{path} does not satisfy its contract: {exc}") from exc
