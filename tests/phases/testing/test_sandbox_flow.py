import shutil
import subprocess
from pathlib import Path

import pytest
from pydantic import ValidationError

from aise.adapters import FileCoverage, TestCase, TestReport
from aise.adapters.python import PythonAdapter
from aise.core import Completion, ScriptedLLM
from aise.phases.testing import (
    CompletedExecution,
    RunSequence,
    TestAgent,
    canonical_sha256,
    fingerprint,
    load_run_sequence,
    load_test_plan,
)
from aise.phases.testing.mutations import apply_mutation, candidate_mutations
from aise.phases.testing.render import PLAN_FILE, REPORT_FILE
from aise.phases.testing.staging import source_snapshot, staged_workspace
from aise.store import Author, FileChange, Workspace

from .conftest import approved_inputs, valid_plan
from .test_agent_draft import clean_reviews, context, generated_files, planning_output, says
from .test_models import GIT_SHA, run


def report(status: str = "passed") -> TestReport:
    nodeids = [
        "tests/unit/test_service.py::test_add_task",
        "tests/integration/test_service.py::test_complete_task",
        "tests/system/test_performance.py::test_response_time",
    ]
    tests = (
        [
            TestCase(
                nodeid=nodeid,
                file=nodeid.split("::", 1)[0],
                line=1,
                outcome="failed" if status == "failed" and index == 0 else "passed",
                duration_s=0.01,
                message="failed" if status == "failed" and index == 0 else None,
            )
            for index, nodeid in enumerate(nodeids)
        ]
        if status in ("passed", "failed")
        else []
    )
    source_paths = [
        "src/todo/__init__.py",
        "src/todo/cli.py",
        "src/todo/domain.py",
        "src/todo/repository.py",
        "src/todo/service.py",
    ]
    details = (
        {
            path: FileCoverage(
                line_rate=1.0,
                branch_rate=1.0,
                statements_covered=10,
                statements_total=10,
                branches_covered=2,
                branches_total=2,
            )
            for path in source_paths
        }
        if status in ("passed", "failed")
        else {}
    )
    return TestReport(
        status=status,
        tests=tests,
        coverage={path: 1.0 for path in details},
        duration_s=0.25,
        output_tail=status,
        coverage_details=details,
    )


class RecordingAdapter(PythonAdapter):
    def __init__(self, result: TestReport | Exception) -> None:
        self.result = result
        self.calls: list[tuple[Path, list[str] | None, bool]] = []
        self.seen_files: dict[str, bytes] = {}

    async def run_tests(
        self,
        root: Path,
        select: list[str] | None = None,
        timeout_s: float = 300,
        *,
        branch_coverage: bool = False,
    ) -> TestReport:
        self.calls.append((root, select, branch_coverage))
        self.seen_files = {
            path.relative_to(root).as_posix(): path.read_bytes()
            for path in root.rglob("*")
            if path.is_file()
        }
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def scripts() -> list[Completion]:
    return [
        says(planning_output()),
        *(says(item) for item in generated_files()),
        *(says(item) for item in clean_reviews()),
    ]


def test_run_sequence_enforces_final_links_fingerprints_and_attempt_limit() -> None:
    selected = run("run-1", kind="selected")
    with pytest.raises(ValidationError, match="passing full"):
        RunSequence(
            id="sequence-1",
            trigger="initial",
            trigger_commit_sha=GIT_SHA,
            runs=[selected],
            final_full_run_id=selected.id,
        )

    first = run("run-1")
    mismatched = run("run-2", previous=first.id, source_sha="e" * 64)
    with pytest.raises(ValidationError, match="identical input fingerprints"):
        RunSequence(
            id="sequence-1",
            trigger="initial",
            trigger_commit_sha=GIT_SHA,
            runs=[first, mismatched],
        )

    attempts = [run(f"run-{index}") for index in range(21)]
    with pytest.raises(ValidationError, match="at most 20"):
        RunSequence(
            id="sequence-1",
            trigger="initial",
            trigger_commit_sha=GIT_SHA,
            runs=attempts,
        )


@pytest.mark.asyncio
async def test_full_run_uses_isolated_candidate_and_persists_one_linked_commit(
    tmp_path: Path,
) -> None:
    adapter = RecordingAdapter(report())
    ctx = context(tmp_path, ScriptedLLM(scripts()))
    ctx.adapter = adapter
    source_commit = ctx.workspace.history(limit=1)[0].sha

    outcome = await TestAgent().draft(ctx)

    assert outcome.commit is not None and outcome.questions == []
    assert len(adapter.calls) == 1
    staged, selected, branch_coverage = adapter.calls[0]
    assert not staged.exists()
    assert selected is None and branch_coverage is True
    for item in generated_files():
        assert adapter.seen_files[item.path] == item.content.encode()
        assert ctx.workspace.read(item.path) == item.content
    assert PLAN_FILE in outcome.commit.files and REPORT_FILE in outcome.commit.files
    plan = load_test_plan(ctx.workspace)
    sequence = load_run_sequence(ctx.workspace)
    [run] = sequence.runs
    assert sequence.final_full_run_id == run.id
    assert run.source_commit_sha == source_commit
    assert run.plan_sha256 == canonical_sha256(plan)
    assert run.source_sha256 == plan.inputs.source_sha256
    assert run.tests_sha256 == fingerprint(
        {item.path: item.content.encode() for item in generated_files()}
    )
    assert ctx.workspace.history(limit=1)[0].sha == outcome.commit.sha


@pytest.mark.parametrize(
    ("status", "classification", "owner", "expected_model_calls"),
    [
        ("failed", "unknown", "unknown", 8),
        ("error", "test_defect", "tests", 7),
        ("timeout", "environment", "environment", 7),
    ],
)
@pytest.mark.asyncio
async def test_nonpassing_completed_run_is_persisted_without_final_success(
    tmp_path: Path,
    status: str,
    classification: str,
    owner: str,
    expected_model_calls: int,
) -> None:
    adapter = RecordingAdapter(report(status))
    llm_scripts = scripts()
    if status == "failed":
        from .test_agent_failures import unknown_diagnosis

        llm_scripts.append(says(unknown_diagnosis(evidence="failed: failed")))
    llm = ScriptedLLM(llm_scripts)
    ctx = context(tmp_path, llm)
    ctx.adapter = adapter

    outcome = await TestAgent().draft(ctx)

    assert outcome.commit is not None and outcome.questions
    sequence = load_run_sequence(ctx.workspace)
    assert sequence.final_full_run_id is None
    execution = sequence.runs[0].execution
    assert isinstance(execution, CompletedExecution)
    assert execution.report.status == status
    [diagnosis] = sequence.runs[0].diagnoses
    assert diagnosis.classification == classification
    assert diagnosis.recommendation.owner == owner
    assert len(llm.calls) == expected_model_calls


@pytest.mark.asyncio
async def test_reported_pass_with_invalid_evidence_is_persisted_but_not_final(
    tmp_path: Path,
) -> None:
    invalid = report().model_copy(update={"coverage_details": {}})
    adapter = RecordingAdapter(invalid)
    ctx = context(tmp_path, ScriptedLLM(scripts()))
    ctx.adapter = adapter

    outcome = await TestAgent().draft(ctx)

    assert outcome.commit is not None and outcome.questions
    sequence = load_run_sequence(ctx.workspace)
    assert sequence.final_full_run_id is None
    assert any(item.rule == "missing-coverage-details" for item in sequence.runs[0].findings)


@pytest.mark.asyncio
async def test_unexpected_execution_failure_does_not_persist_candidate(tmp_path: Path) -> None:
    adapter = RecordingAdapter(RuntimeError("unexpected"))
    ctx = context(tmp_path, ScriptedLLM(scripts()))
    ctx.adapter = adapter
    before = ctx.workspace.history(limit=1)[0].sha

    with pytest.raises(RuntimeError, match="unexpected"):
        await TestAgent().draft(ctx)

    assert ctx.workspace.history(limit=1)[0].sha == before
    assert not (ctx.workspace.root / PLAN_FILE).exists()
    assert not (ctx.workspace.root / REPORT_FILE).exists()


# --- real Docker P5 path -------------------------------------------------------------

DOCKER_FIXTURE = Path(__file__).parents[2] / "adapters" / "fixtures" / "todo"


def docker_fixture(tmp_path: Path) -> Path:
    target = tmp_path / "todo"
    shutil.copytree(
        DOCKER_FIXTURE,
        target,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache"),
    )
    return target


@pytest.mark.docker
async def test_real_docker_pass_has_count_backed_coverage_and_selected_rerun(
    tmp_path: Path,
) -> None:
    root = docker_fixture(tmp_path)
    adapter = PythonAdapter()

    full = await adapter.run_tests(root, branch_coverage=True, timeout_s=180)
    helper = "tests/test_service.py::test_add_task"
    selected = await adapter.run_tests(root, select=[helper], branch_coverage=True, timeout_s=180)

    assert full.status == "passed", full.output_tail
    assert full.coverage_details
    assert any(
        item.branches_total and item.branches_total > 0 for item in full.coverage_details.values()
    )
    assert [item.outcome for item in full.tests] and all(
        item.outcome == "passed" for item in full.tests
    )
    assert selected.status == "passed"
    assert [item.nodeid for item in selected.tests] == [helper]
    assert selected.tests[0].outcome == "passed"


@pytest.mark.docker
async def test_real_docker_injected_bug_fails_and_selected_rerun_is_exact(
    tmp_path: Path,
) -> None:
    root = docker_fixture(tmp_path)
    util = root / "src/todo/util.py"
    util.write_text(util.read_text().replace('"-".join', '"_".join'))

    report = await PythonAdapter().run_tests(root, branch_coverage=True, timeout_s=180)
    assert report.status == "failed"
    first = next(item for item in report.tests if "::test_normalise[" in item.nodeid)
    assert first.outcome == "failed"

    rerun = await PythonAdapter().run_tests(root, select=[first.nodeid], timeout_s=180)

    assert [item.nodeid for item in rerun.tests] == [first.nodeid]
    assert rerun.tests[0].outcome == "failed"


@pytest.mark.docker
async def test_real_docker_collection_error_is_reported_without_hiding_other_tests(
    tmp_path: Path,
) -> None:
    root = docker_fixture(tmp_path)
    (root / "tests/test_broken.py").write_text("def test_broken(:\n    pass\n")

    report = await PythonAdapter().run_tests(root, timeout_s=180)

    assert report.status == "failed"
    [broken] = [item for item in report.failed() if item.nodeid.startswith("tests/test_broken.py")]
    assert broken.outcome == "error"
    evidence = f"{broken.message} {broken.details} {report.output_tail}"
    assert "SyntaxError" in evidence or "invalid syntax" in evidence
    assert any(item.outcome == "passed" for item in report.tests)


@pytest.mark.docker
async def test_real_docker_timeout_is_reported_and_leaves_no_running_container(
    tmp_path: Path,
) -> None:
    root = docker_fixture(tmp_path)
    (root / "tests/test_slow.py").write_text(
        "import time\n\ndef test_slow():\n    time.sleep(30)\n"
    )

    report = await PythonAdapter().run_tests(root, timeout_s=2)

    assert report.status == "timeout"
    running = subprocess.run(
        ["docker", "ps", "--filter", "name=aise-", "--format", "{{.Names}}"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    assert "aise-" not in running


@pytest.mark.docker
async def test_real_docker_candidates_cannot_write_the_workspace_or_reach_the_network(
    tmp_path: Path,
) -> None:
    root = docker_fixture(tmp_path)
    source = root / "src/todo/util.py"
    before = source.read_bytes()
    (root / "tests/test_hostile.py").write_text(
        "import socket\n"
        "def test_write_workspace():\n"
        "    open('/work/src/todo/util.py', 'w').write('pwned')\n"
        "def test_network():\n"
        "    socket.create_connection(('1.1.1.1', 53), timeout=3)\n"
    )

    report = await PythonAdapter().run_tests(root, timeout_s=180)

    outcomes = {item.nodeid.split("::")[-1]: item.outcome for item in report.tests}
    assert outcomes["test_write_workspace"] == "failed"
    assert outcomes["test_network"] == "failed"
    assert source.read_bytes() == before


def mutation_workspace(tmp_path: Path) -> Workspace:
    fixture = docker_fixture(tmp_path / "fixture")
    workspace = Workspace.create(
        tmp_path / "workspace" / "todo", name="todo", description="P5 Docker fixture"
    )
    files = []
    for path in sorted(fixture.rglob("*")):
        if path.is_file() and ".git" not in path.parts:
            relative = path.relative_to(fixture).as_posix()
            if "__pycache__" in path.parts or path.suffix == ".pyc":
                continue
            files.append(FileChange(path=relative, content=path.read_text()))
    workspace.save(files, Author(kind="agent", name="test-agent"), "P5 Docker fixture")
    return workspace


def mutation_plan(workspace: Workspace):
    plan = valid_plan(
        approved_inputs()[-1],
        {path: content.encode() for path, content in _current_tests(workspace).items()},
    )
    scenario = plan.scenarios[0].model_copy(update={"target_file": "tests/test_service.py"})
    return plan.model_copy(update={"scenarios": [scenario]})


def _current_tests(workspace: Workspace) -> dict[str, str]:
    return {
        path: workspace.read(path)
        for path in workspace.files()
        if path.startswith("tests/") and path.endswith(".py")
    }


def _test_bytes(workspace: Workspace) -> dict[str, bytes]:
    return {path: content.encode() for path, content in _current_tests(workspace).items()}


@pytest.mark.docker
async def test_real_docker_mutation_fails_mapped_test_and_exact_restoration_passes(
    tmp_path: Path,
) -> None:
    workspace = mutation_workspace(tmp_path)
    source = {
        path: content.decode()
        for path, content in source_snapshot(workspace).items()
        if path.endswith(".py")
    }
    plan = mutation_plan(workspace)
    mutations = candidate_mutations(plan, source, _current_tests(workspace))
    mutation = next(item for item in mutations if item.path == "src/todo/service.py")
    original = workspace.read("src/todo/service.py")
    adapter = PythonAdapter()
    candidates = _test_bytes(workspace)

    with staged_workspace(workspace, candidates, source=source_snapshot(workspace)) as staged:
        baseline = await adapter.run_tests(staged, branch_coverage=True, timeout_s=180)
    mutated_source = source_snapshot(
        workspace,
        {mutation.path: mutation.mutated.encode()},
    )
    with staged_workspace(workspace, candidates, source=mutated_source) as staged:
        injected = await adapter.run_tests(
            staged,
            select=list(mutation.nodeids),
            branch_coverage=True,
            timeout_s=180,
        )
    with staged_workspace(workspace, candidates, source=source_snapshot(workspace)) as staged:
        restored = await adapter.run_tests(staged, branch_coverage=True, timeout_s=180)

    assert baseline.status == "passed", baseline.output_tail
    assert injected.status == "failed"
    assert any(item.nodeid in mutation.nodeids for item in injected.failed())
    assert restored.status == "passed", restored.output_tail
    assert workspace.read("src/todo/service.py") == original
    assert apply_mutation(source, mutation)[mutation.path] == mutation.mutated
