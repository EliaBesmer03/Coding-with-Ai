from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from aise.adapters import CodeModel
from aise.phases.testing import (
    DefectProof,
    MutationReport,
    MutationResult,
    RunSequence,
    TestingArtifactError,
    TestPlan,
    check_test_run,
    load_defect_proof,
    load_mutation_report,
    load_run_sequence,
    load_test_plan,
    render_acceptance,
    render_defect_proof,
    render_mutations,
    render_plan,
    render_run,
)
from aise.store import Author, FileChange, Workspace

from .test_models import GIT_SHA, SHA_A, SHA_B, SHA_D, patch, plan_data, run

AGENT = Author(kind="agent", name="testing-agent")


def workspace(tmp_path: Path) -> Workspace:
    return Workspace.create(tmp_path / "todo", name="Todo", description="A todo app")


def evidence() -> tuple[TestPlan, RunSequence, MutationReport, DefectProof]:
    plan = TestPlan.model_validate(plan_data())
    sequence = RunSequence(
        id="sequence-1",
        trigger="initial",
        trigger_commit_sha=GIT_SHA,
        runs=[run("run-1")],
        final_full_run_id="run-1",
    )
    mutation = patch()
    injected = run(
        "injected", kind="selected", status="failed", source_sha="c" * 64, source_commit=None
    )
    proof = DefectProof(
        baseline=run("baseline"),
        mutation=mutation,
        injected_failure=injected,
        restored=run("restored"),
    )
    report = MutationReport(
        plan_sha256=SHA_A,
        source_sha256=SHA_D,
        tests_sha256=SHA_B,
        results=[
            MutationResult(
                patch=mutation,
                outcome="killed",
                run=injected,
                killing_tests=["tests/unit/test_service.py::test_create_task_stores_new_task"],
            )
        ],
        defect_proof=proof,
    )
    return plan, sequence, report, proof


def test_json_and_acceptance_rendering_are_byte_stable() -> None:
    plan, sequence, mutation, proof = evidence()

    rendered = [
        render_plan(plan),
        render_run(sequence),
        render_mutations(mutation),
        render_defect_proof(proof),
    ]

    assert all(text.endswith("\n") for text in rendered)
    assert rendered == [
        render_plan(plan),
        render_run(sequence),
        render_mutations(mutation),
        render_defect_proof(proof),
    ]
    acceptance = render_acceptance(plan)
    assert "TST-1" in acceptance and "Create a task" in acceptance
    assert acceptance == render_acceptance(plan)


@pytest.mark.parametrize(
    ("path", "render", "load", "index"),
    [
        ("tests/aise-plan.json", render_plan, load_test_plan, 0),
        ("tests/aise-report.json", render_run, load_run_sequence, 1),
        ("tests/aise-mutation-report.json", render_mutations, load_mutation_report, 2),
        ("tests/aise-defect-proof.json", render_defect_proof, load_defect_proof, 3),
    ],
)
def test_loaders_round_trip_and_reject_malformed_or_oversized_content(
    tmp_path: Path,
    path: str,
    render: Callable[[Any], str],
    load: Callable[[Workspace], Any],
    index: int,
) -> None:
    target = workspace(tmp_path)
    model = evidence()[index]
    target.save([FileChange(path=path, content=render(model))], AGENT, "testing evidence")

    assert load(target) == model

    (target.root / path).write_text("{not json")
    with pytest.raises(TestingArtifactError):
        load(target)
    (target.root / path).write_bytes(b" " * (5 * 1024 * 1024 + 1))
    with pytest.raises(TestingArtifactError, match="larger"):
        load(target)


def test_backward_readable_report_without_counts_is_not_current_evidence(tmp_path: Path) -> None:
    target = workspace(tmp_path)
    plan, sequence, _, _ = evidence()
    target.save(
        [FileChange(path="tests/aise-report.json", content=render_run(sequence))],
        AGENT,
        "legacy report",
    )

    restored = load_run_sequence(target)
    source_commit = restored.runs[0].source_commit_sha
    assert source_commit is not None
    found = check_test_run(
        plan,
        restored.runs[0],
        CodeModel(modules=[]),
        expected_plan_sha256=restored.runs[0].plan_sha256,
        expected_tests_sha256=restored.runs[0].tests_sha256,
        expected_source_commit_sha=source_commit,
    )

    assert any(item.rule == "missing-coverage-details" for item in found)
