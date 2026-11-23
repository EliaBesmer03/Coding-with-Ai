import difflib
import hashlib
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from pydantic import TypeAdapter, ValidationError

from aise.adapters import TestCase, TestReport
from aise.phases.testing import (
    CompletedExecution,
    DefectProof,
    Execution,
    ExecutionError,
    FixRecommendation,
    InputFingerprints,
    ManagedTestFile,
    MutationPatch,
    MutationReport,
    MutationResult,
    Oracle,
    RunEvidence,
    RunSequence,
    TestFinding,
    TestPlan,
    TestProposalPayload,
    TestRevision,
    TestScenario,
    fingerprint,
)

SHA_A = "a" * 64
SHA_B = "b" * 64
SHA_C = "c" * 64
SHA_D = "d" * 64
GIT_SHA = "1" * 40
NOW = datetime(2026, 11, 6, tzinfo=UTC)


def scenario_data(**updates: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": "TST-1",
        "title": "Create a task",
        "level": "unit",
        "automated": True,
        "requirements": ["REQ-1"],
        "acceptance": [{"requirement_id": "REQ-1", "criterion": 1}],
        "code_targets": [{"path": "src/todo/service.py", "element": "TaskService.create"}],
        "arrange": ["An empty task repository"],
        "action": "Create a task named Buy milk.",
        "oracle": {
            "kind": "state",
            "expected": "The repository contains exactly the new task.",
            "sources": [{"kind": "artifact", "ref": "REQ-1"}],
        },
        "target_file": "tests/unit/test_service.py",
        "test_name": "test_create_task_stores_new_task",
    }
    data.update(updates)
    return data


def plan_data(**updates: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "package": "todo",
        "inputs": {
            "requirements_sha256": SHA_A,
            "design_sha256": SHA_B,
            "code_plan_sha256": SHA_C,
            "source_sha256": SHA_D,
        },
        "scenarios": [scenario_data()],
        "managed_files": [
            {"path": "tests/unit/test_service.py", "sha256": SHA_A, "origin": "generated"}
        ],
    }
    data.update(updates)
    return data


def report(status: str, *, failed: bool = False) -> TestReport:
    tests = []
    if failed:
        tests = [
            TestCase(
                nodeid="tests/unit/test_service.py::test_create_task_stores_new_task",
                file="tests/unit/test_service.py",
                line=4,
                outcome="failed",
                duration_s=0.1,
                message="assert False",
            )
        ]
    return TestReport(status=status, tests=tests, coverage={}, duration_s=0.2, output_tail=status)


def run(
    id: str,
    *,
    kind: str = "full",
    status: str = "passed",
    previous: str | None = None,
    source_sha: str = SHA_D,
    source_commit: str | None = GIT_SHA,
) -> RunEvidence:
    return RunEvidence.model_validate(
        {
            "id": id,
            "kind": kind,
            "previous_run_id": previous,
            "selected_nodeids": (
                ["tests/unit/test_service.py::test_create_task_stores_new_task"]
                if kind == "selected"
                else []
            ),
            "started_at": NOW,
            "finished_at": NOW + timedelta(seconds=1),
            "plan_sha256": SHA_A,
            "source_sha256": source_sha,
            "tests_sha256": SHA_B,
            "source_commit_sha": source_commit,
            "execution": CompletedExecution(report=report(status, failed=status == "failed")),
        }
    )


def patch() -> MutationPatch:
    return MutationPatch(
        id="MUT-1",
        path="src/todo/service.py",
        line=12,
        operator="negate-condition",
        original_sha256=SHA_A,
        mutated_sha256=SHA_B,
        original_source_sha256=SHA_D,
        mutated_source_sha256=SHA_C,
        unified_diff="@@ -12 +12 @@\n-if ready:\n+if not ready:\n",
    )


SOURCE_BEFORE = "def ready(value: bool) -> bool:\n    return value\n"
SOURCE_AFTER = "def ready(value: bool) -> bool:\n    return None\n"


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def exact_patch(
    *,
    original: str = SOURCE_BEFORE,
    mutated: str = SOURCE_AFTER,
    source_files: dict[str, str] | None = None,
) -> MutationPatch:
    files = source_files or {"src/todo/service.py": original}
    original_source = fingerprint({path: text.encode() for path, text in files.items()})
    mutated_files = {**files, "src/todo/service.py": mutated}
    unified = "".join(
        difflib.unified_diff(
            original.splitlines(keepends=True),
            mutated.splitlines(keepends=True),
            fromfile="src/todo/service.py",
            tofile="src/todo/service.py",
        )
    )
    return MutationPatch(
        id="MUT-EXACT",
        path="src/todo/service.py",
        line=2,
        operator="replace-return",
        original_sha256=digest(original),
        mutated_sha256=digest(mutated),
        original_source_sha256=original_source,
        mutated_source_sha256=fingerprint(
            {path: text.encode() for path, text in mutated_files.items()}
        ),
        unified_diff=unified,
        original_content=original,
        mutated_content=mutated,
    )


def second_patch() -> MutationPatch:
    return patch().model_copy(
        update={
            "id": "MUT-2",
            "line": 20,
            "original_sha256": SHA_B,
            "mutated_sha256": SHA_C,
        }
    )


def test_plan_models_round_trip_and_mutable_defaults_are_isolated() -> None:
    plan = TestPlan.model_validate(plan_data())
    restored = TestPlan.model_validate_json(plan.model_dump_json())
    first = run("first")
    second = run("second")

    first.findings.append(TestFinding(rule="trace", severity="warning", message="Missing trace"))

    assert restored == plan
    assert second.findings == []
    assert plan.line_coverage_target == 0.8
    assert plan.branch_coverage_target == 0.7


def test_oracle_and_execution_discriminators_are_strict() -> None:
    artifact = TypeAdapter(Execution).validate_python(
        {
            "kind": "execution_error",
            "stage": "daemon",
            "error_type": "Docker",
            "message": "Unavailable",
            "recovery": "Start Docker",
        }
    )

    assert isinstance(artifact, ExecutionError)
    with pytest.raises(ValidationError):
        TypeAdapter(Execution).validate_python({"kind": "unknown"})
    with pytest.raises(ValidationError):
        Oracle.model_validate(
            {"kind": "exact", "expected": "x", "sources": [{"kind": "web", "ref": "x"}]}
        )


@pytest.mark.parametrize(
    "updates",
    [
        {"automated": True, "test_name": None},
        {"automated": True, "manual_reason": "Browser only"},
        {
            "automated": True,
            "oracle": {
                "kind": "manual",
                "expected": "Look",
                "sources": [{"kind": "artifact", "ref": "REQ-1"}],
            },
        },
        {"automated": False, "level": "unit", "test_name": None, "manual_reason": "Visual"},
        {
            "automated": False,
            "level": "acceptance",
            "test_name": "test_x",
            "manual_reason": "Visual",
        },
    ],
)
def test_scenario_rejects_inconsistent_automated_and_manual_fields(updates: dict[str, Any]) -> None:
    with pytest.raises(ValidationError, match=r"automated|manual"):
        TestScenario.model_validate(scenario_data(**updates))


def test_plan_rejects_duplicate_ids_paths_and_invalid_hashes() -> None:
    duplicate = scenario_data()
    duplicate["title"] = "Duplicate"

    with pytest.raises(ValidationError, match="scenario ids"):
        TestPlan.model_validate(plan_data(scenarios=[scenario_data(), duplicate]))
    with pytest.raises(ValidationError, match="managed file paths"):
        TestPlan.model_validate(
            plan_data(
                managed_files=[
                    {"path": "tests/unit/test_service.py", "sha256": SHA_A, "origin": "generated"},
                    {"path": "tests/unit/test_service.py", "sha256": SHA_B, "origin": "generated"},
                ]
            )
        )
    with pytest.raises(ValidationError):
        InputFingerprints(
            requirements_sha256="short",
            design_sha256=SHA_B,
            code_plan_sha256=SHA_C,
            source_sha256=SHA_D,
        )


@pytest.mark.parametrize(
    "data",
    [
        scenario_data(title="x" * 513),
        scenario_data(action="x" * 16_385),
        scenario_data(requirements=[f"REQ-{index}" for index in range(65)]),
    ],
)
def test_text_and_collection_bounds_are_enforced(data: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        TestScenario.model_validate(data)

    invalid_rate = plan_data(line_coverage_target=1.1)
    with pytest.raises(ValidationError):
        TestPlan.model_validate(invalid_rate)


def test_paths_and_adoption_provenance_are_validated() -> None:
    with pytest.raises(ValidationError, match="path"):
        ManagedTestFile(path="../outside.py", sha256=SHA_A, origin="generated")
    with pytest.raises(ValidationError, match="adoption"):
        ManagedTestFile(path="tests/test_existing.py", sha256=SHA_A, origin="adopted")
    with pytest.raises(ValidationError, match="adoption"):
        ManagedTestFile(
            path="tests/test_generated.py",
            sha256=SHA_A,
            origin="generated",
            adoption_approval={
                "proposal_id": "proposal-1",
                "option_index": 0,
                "option_sha256": SHA_B,
            },
        )


def test_run_sequence_requires_exact_links_and_a_last_passing_full_run() -> None:
    first = run("run-1")
    second = run("run-2", previous="wrong")

    with pytest.raises(ValidationError, match="previous_run_id"):
        RunSequence(
            id="sequence-1",
            trigger="initial",
            trigger_commit_sha=GIT_SHA,
            runs=[first, second],
            final_full_run_id="run-2",
        )
    with pytest.raises(ValidationError, match="passing full"):
        RunSequence(
            id="sequence-1",
            trigger="initial",
            trigger_commit_sha=GIT_SHA,
            runs=[run("run-1", status="failed")],
            final_full_run_id="run-1",
        )
    with pytest.raises(ValidationError, match="source commit"):
        RunSequence(
            id="sequence-1",
            trigger="initial",
            trigger_commit_sha=GIT_SHA,
            runs=[run("run-1", source_commit=None)],
        )


def test_product_fix_recommendation_requires_a_typed_code_request() -> None:
    with pytest.raises(ValidationError, match="code_request"):
        FixRecommendation(
            owner="code",
            summary="Product defect",
            evidence=["failed assertion"],
            action="Fix task creation",
        )


def test_valid_mutation_proof_round_trips() -> None:
    mutation = patch()
    baseline = run("baseline")
    injected = run(
        "injected", kind="selected", status="failed", source_sha=SHA_C, source_commit=None
    )
    restored = run("restored")
    proof = DefectProof(
        baseline=baseline,
        mutation=mutation,
        injected_failure=injected,
        restored=restored,
    )
    result = MutationResult(
        patch=mutation,
        outcome="killed",
        run=injected,
        killing_tests=["tests/unit/test_service.py::test_create_task_stores_new_task"],
    )
    mutation_report = MutationReport(
        plan_sha256=SHA_A,
        source_sha256=SHA_D,
        tests_sha256=SHA_B,
        results=[result],
        defect_proof=proof,
    )

    assert MutationReport.model_validate_json(mutation_report.model_dump_json()) == mutation_report


def test_exact_mutation_patch_reconstructs_file_and_tree() -> None:
    files = {
        "pyproject.toml": "[project]\nname = 'todo'\n",
        "src/todo/service.py": SOURCE_BEFORE,
        "src/todo/domain.py": "class Task:\n    pass\n",
    }
    patch = exact_patch(source_files=files)
    report = MutationReport(
        plan_sha256=SHA_A,
        source_sha256=patch.original_source_sha256,
        tests_sha256=SHA_B,
        results=[MutationResult(patch=patch, outcome="equivalent", explanation="same result")],
        source_files=files,
    )
    mutated_tree = {**files, patch.path: patch.mutated_content or ""}

    assert report.source_files == files
    assert patch.original_sha256 == digest(files[patch.path])
    assert patch.mutated_sha256 == digest(patch.mutated_content or "")
    assert patch.mutated_source_sha256 == fingerprint(
        {path: text.encode() for path, text in mutated_tree.items()}
    )
    assert MutationReport.model_validate_json(report.model_dump_json()) == report


def test_exact_mutation_patch_rejects_tampered_diff_and_content_hashes() -> None:
    patch = exact_patch()
    tampered = patch.model_copy(update={"unified_diff": patch.unified_diff + " "})
    wrong_hash = patch.model_copy(update={"mutated_sha256": SHA_A})

    with pytest.raises(ValidationError, match="unified_diff"):
        MutationPatch.model_validate(tampered.model_dump())
    with pytest.raises(ValidationError, match="mutated_content"):
        MutationPatch.model_validate(wrong_hash.model_dump())


def test_mutation_report_rejects_tampered_source_tree_and_mutated_fingerprint() -> None:
    files = {
        "pyproject.toml": "[project]\nname = 'todo'\n",
        "src/todo/service.py": SOURCE_BEFORE,
    }
    patch = exact_patch(source_files=files)
    result = MutationResult(patch=patch, outcome="equivalent", explanation="same result")
    with pytest.raises(ValidationError, match=r"source_files|source_sha256"):
        MutationReport(
            plan_sha256=SHA_A,
            source_sha256=patch.original_source_sha256,
            tests_sha256=SHA_B,
            results=[result],
            source_files={**files, patch.path: SOURCE_BEFORE + "\n"},
        )
    with pytest.raises(ValidationError, match="mutated_source_sha256"):
        MutationReport(
            plan_sha256=SHA_A,
            source_sha256=patch.original_source_sha256,
            tests_sha256=SHA_B,
            results=[
                MutationResult(
                    patch=patch.model_copy(update={"mutated_source_sha256": SHA_A}),
                    outcome="equivalent",
                    explanation="same result",
                )
            ],
            source_files=files,
        )


@pytest.mark.parametrize(
    "result",
    [
        {
            "outcome": "killed",
            "run": run(
                "failed", kind="selected", status="failed", source_sha=SHA_C, source_commit=None
            ),
            "killing_tests": [],
        },
        {
            "outcome": "survived",
            "run": run(
                "failed", kind="selected", status="failed", source_sha=SHA_C, source_commit=None
            ),
        },
        {"outcome": "equivalent", "run": None, "explanation": None},
    ],
)
def test_mutation_outcomes_require_matching_evidence(result: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        MutationResult.model_validate({"patch": patch(), **result})


def test_mutation_evidence_rejects_spliced_plan_suite_source_and_killing_tests() -> None:
    mutation = patch()
    injected = run(
        "injected", kind="selected", status="failed", source_sha=SHA_C, source_commit=None
    )
    killed = MutationResult(
        patch=mutation,
        outcome="killed",
        run=injected,
        killing_tests=["tests/unit/test_service.py::test_create_task_stores_new_task"],
    )
    for fields in (
        {"source_sha256": SHA_B},
        {"plan_sha256": SHA_B},
        {"tests_sha256": SHA_C},
    ):
        with pytest.raises(ValidationError):
            MutationReport(
                **{
                    "plan_sha256": SHA_A,
                    "source_sha256": SHA_D,
                    "tests_sha256": SHA_B,
                    **fields,
                },
                results=[killed],
            )
    with pytest.raises(ValidationError, match="killing_tests"):
        MutationResult(
            patch=mutation,
            outcome="killed",
            run=injected,
            killing_tests=["tests/unit/test_service.py::test_other"],
        )


def test_defect_proof_rejects_cross_mutant_and_failed_restoration_evidence() -> None:
    mutation = patch()
    baseline = run("baseline")
    injected = run(
        "injected", kind="selected", status="failed", source_sha=SHA_C, source_commit=None
    )
    restored = run("restored")
    with pytest.raises(ValidationError, match="passing full"):
        DefectProof(
            baseline=baseline,
            mutation=mutation,
            injected_failure=injected,
            restored=run("restored", status="failed"),
        )
    with pytest.raises(ValidationError, match="exactly one killed"):
        MutationReport(
            plan_sha256=SHA_A,
            source_sha256=SHA_D,
            tests_sha256=SHA_B,
            results=[
                MutationResult(
                    patch=second_patch(),
                    outcome="killed",
                    run=injected,
                    killing_tests=["tests/unit/test_service.py::test_create_task_stores_new_task"],
                )
            ],
            defect_proof=DefectProof(
                baseline=baseline,
                mutation=mutation,
                injected_failure=injected,
                restored=restored,
            ),
        )


def test_public_revision_and_proposal_payload_validate_nested_contracts() -> None:
    revision = TestRevision(
        explanation="Improve the state assertion.",
        oracle_impact="Uses the same approved requirement source.",
        trace_impact="No trace mapping changes.",
        affected_nodeids=["tests/unit/test_service.py::test_create_task_stores_new_task"],
        edits=[
            {
                "op": "replace",
                "path": "tests/unit/test_service.py",
                "content": "def test_create(): ...\n",
                "expected_sha256": SHA_A,
            }
        ],
    )
    payload = TestProposalPayload(
        plan=TestPlan.model_validate(plan_data()),
        revision=revision,
        input_sha256=SHA_B,
        findings=[],
    )

    assert payload.revision.edits[0].path == "tests/unit/test_service.py"
