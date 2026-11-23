import ast
from pathlib import Path

import pytest

from aise.adapters import TestExecutionError, TestReport
from aise.core import ScriptedLLM
from aise.phases.testing import (
    TestAgent,
    canonical_sha256,
    fingerprint,
    load_mutation_report,
)
from aise.phases.testing.models import InputFingerprints, ManagedTestFile, TestPlan
from aise.phases.testing.mutations import (
    MAX_MUTANTS,
    CandidateMutation,
    MutationError,
    apply_mutation,
    candidate_mutations,
    mutation_score,
    source_fingerprint,
)
from aise.phases.testing.render import DEFECT_PROOF_FILE, MUTATION_FILE
from aise.phases.testing.staging import staged_workspace
from aise.store import FileChange

from ..codegen.conftest import clean_files, todo_plan
from .test_agent_draft import context, generated_files, planning_output, prompt, says
from .test_agent_failures import unknown_diagnosis
from .test_agent_revise import says_text
from .test_sandbox_flow import RecordingAdapter, report, scripts


class MutationAdapter(RecordingAdapter):
    """Deterministic result driven by whether staged source differs from approved source."""

    def __init__(self, approved: dict[str, bytes]) -> None:
        super().__init__(report())
        self.approved = approved
        self.fail_after_mutation = False
        self.survive_after_mutation = False
        self.timeout_after_mutation = False
        self.error_after_mutation = False
        self.fail_restoration = False
        self.mutated_seen: list[bool] = []

    async def run_tests(
        self,
        root: Path,
        select: list[str] | None = None,
        timeout_s: float = 300,
        *,
        branch_coverage: bool = False,
    ) -> TestReport:
        mutated = self._source(root) != self.approved
        self.mutated_seen.append(mutated)
        self.calls.append((root, select, branch_coverage))
        if mutated and self.error_after_mutation:
            raise TestExecutionError("container_run", "mutated container failed safely")
        if mutated and self.timeout_after_mutation:
            return report().model_copy(update={"status": "timeout", "tests": []})
        if mutated and self.survive_after_mutation and self.mutated_seen.count(True) == 1:
            return report()
        if mutated and self.fail_after_mutation:
            full = report("failed")
            selected = [item for item in full.tests if item.nodeid in (select or [])]
            return full.model_copy(update={"tests": selected or full.tests[:1]})
        if not mutated and self.fail_restoration and self.mutated_seen.count(True) > 0:
            return report("failed")
        if select is not None:
            return report().model_copy(
                update={"tests": [item for item in report().tests if item.nodeid in select]}
            )
        return report()

    def _source(self, root: Path) -> dict[str, bytes]:
        return {
            path.relative_to(root).as_posix(): path.read_bytes()
            for path in sorted((root / "src").rglob("*"))
            if path.is_file() and path.name != ".gitkeep"
        }


def source_files() -> dict[str, str]:
    return clean_files()


def generated_test_files() -> dict[str, str]:
    return {item.path: item.content for item in generated_files()}


def plan() -> TestPlan:
    source = {path: text.encode() for path, text in source_files().items()}
    tests = {path: text.encode() for path, text in generated_test_files().items()}
    expected = InputFingerprints(
        requirements_sha256="a" * 64,
        design_sha256="b" * 64,
        code_plan_sha256=canonical_sha256(todo_plan()),
        source_sha256=fingerprint(source),
    )
    scenarios = [
        {**item.model_dump(), "id": f"TST-{index}"}
        for index, item in enumerate(planning_output().scenarios, start=1)
    ]
    return TestPlan(
        package="todo",
        inputs=expected,
        scenarios=scenarios,
        managed_files=[
            ManagedTestFile(path=path, sha256=fingerprint({path: data}), origin="generated")
            for path, data in sorted(tests.items())
        ],
    )


async def prepared(tmp_path: Path, adapter: MutationAdapter | None = None):
    ctx = context(tmp_path, ScriptedLLM(scripts()))
    approved = {path: content.encode() for path, content in _approved_source(ctx).items()}
    ctx.adapter = adapter or MutationAdapter(approved)
    agent = TestAgent()
    drafted = await agent.draft(ctx)
    assert drafted.commit is not None
    if isinstance(ctx.adapter, MutationAdapter):
        ctx.adapter.approved = {
            path: content.encode() for path, content in _approved_source(ctx).items()
        }
    return agent, ctx, ctx.adapter


def _approved_source(ctx) -> dict[str, str]:
    return {
        path: ctx.workspace.read(path)
        for path in sorted(ctx.workspace.files())
        if path.startswith("src/")
    }


def test_candidate_mutations_are_deterministic_mapped_and_bounded() -> None:
    first = candidate_mutations(plan(), source_files(), generated_test_files())
    second = candidate_mutations(plan(), source_files(), generated_test_files())

    assert first == second
    assert 0 < len(first) <= MAX_MUTANTS
    assert len({item.id for item in first}) == len(first)
    assert all(item.nodeids for item in first)
    assert all(item.unified_diff.startswith("--- ") for item in first)


def test_apply_mutation_rejects_changed_source_without_touching_the_input() -> None:
    mutation = candidate_mutations(plan(), source_files(), generated_test_files())[0]
    before = source_files()

    changed = apply_mutation(before, mutation)

    assert changed[mutation.path] == mutation.mutated
    assert source_files() == before
    assert source_fingerprint(changed) != source_fingerprint(before)
    with pytest.raises(MutationError, match="no longer matches"):
        apply_mutation({**before, mutation.path: before[mutation.path] + "\n"}, mutation)


def test_mutation_score_uses_only_killed_and_survived() -> None:
    assert mutation_score(3, 1) == 0.75
    assert mutation_score(0, 1) == 0.0
    assert mutation_score(0, 0) is None


def test_mutation_candidates_skip_non_source_unreadable_and_unmapped_files() -> None:
    approved = plan()
    source = {
        **source_files(),
        "README.md": "if ready:\n    return 1\n",
        "src/todo/broken.py": "if ready:\n",
        "src/todo/empty.py": "",
    }
    unmapped = approved.model_copy(
        update={
            "scenarios": [
                scenario.model_copy(update={"code_targets": []}) for scenario in approved.scenarios
            ]
        }
    )

    assert candidate_mutations(unmapped, source, generated_test_files()) == []
    assert all(item.path.startswith("src/") for item in candidate_mutations(approved, source, {}))


def test_mutation_operators_ignore_code_without_a_safe_single_line_replacement() -> None:
    approved = plan()
    source = {
        "pyproject.toml": "[project]\nname = 'todo'\n",
        "src/todo/service.py": (
            "def add(value: int) -> int:\n"
            "    if (\n"
            "        value > 0\n"
            "    ):\n"
            "        print(value)\n"
            "        return value\n"
            "    return 0\n"
            "\n"
            "def unused() -> int:\n"
            "    return 1\n"
        ),
    }

    found = candidate_mutations(approved, source, generated_test_files())

    assert found
    assert all(item.path == "src/todo/service.py" for item in found)
    assert all(item.operator != "remove-call" for item in found)
    assert all(item.original != item.mutated for item in found)


def test_mutation_helpers_reject_unsafe_spans_without_raising() -> None:
    approved = plan()
    broken = CandidateMutation(
        id="MUT-1",
        path="src/todo/service.py",
        line=1,
        operator="replace-return",
        original=source_files()["src/todo/service.py"],
        mutated=source_files()["src/todo/service.py"] + "\n# changed\n",
        nodeids=("tests/unit/test_service.py::test_add_task",),
        unified_diff="--- src/todo/service.py\n+++ src/todo/service.py\n",
    )

    assert apply_mutation(source_files(), broken)["src/todo/service.py"].endswith("# changed\n")
    assert candidate_mutations(approved, {"src/todo/service.py": "\x00"}, {}) == []


def test_staged_workspace_substitutes_source_only_in_a_temporary_copy(tmp_path: Path) -> None:
    ctx = context(tmp_path, ScriptedLLM([]))
    original = _approved_source(ctx)
    replacement = {path: data.encode() for path, data in original.items()}
    replacement["src/todo/service.py"] += b"\n# mutation\n"

    with staged_workspace(ctx.workspace, {}, source=replacement) as staged:
        assert (staged / "src/todo/service.py").read_bytes() == replacement["src/todo/service.py"]
        assert staged.exists()

    assert not staged.exists()
    assert _approved_source(ctx) == original


@pytest.mark.asyncio
async def test_mutation_probe_records_killed_and_survived_with_defect_proof(
    tmp_path: Path,
) -> None:
    agent, ctx, adapter = await prepared(tmp_path)
    adapter.fail_after_mutation = True
    adapter.survive_after_mutation = True
    before_source = {
        path: ctx.workspace.read(path).encode()
        for path in ctx.workspace.files()
        if path.startswith("src/")
    }
    before_head = ctx.workspace.history(limit=1)[0].sha

    outcome = await agent.revise(ctx, "Analyze test strength")

    mutation_report = load_mutation_report(ctx.workspace)
    assert outcome.commit is not None
    assert set(outcome.commit.files) == {MUTATION_FILE, DEFECT_PROOF_FILE}
    assert 0 < len(mutation_report.results) <= MAX_MUTANTS
    assert {item.outcome for item in mutation_report.results} >= {"killed", "survived"}
    assert mutation_report.defect_proof is not None
    proof = mutation_report.defect_proof
    assert proof.baseline.execution.kind == "completed"
    assert proof.injected_failure.execution.kind == "completed"
    assert proof.restored.execution.kind == "completed"
    assert mutation_report.defect_proof.restored.source_sha256 == mutation_report.source_sha256
    assert ctx.workspace.history(limit=1)[0].sha != before_head
    assert {
        path: ctx.workspace.read(path).encode()
        for path in ctx.workspace.files()
        if path.startswith("src/")
    } == before_source
    assert ctx.workspace.uncommitted_changes() == []


@pytest.mark.asyncio
async def test_mutation_timeout_and_error_are_typed_without_source_changes(
    tmp_path: Path,
) -> None:
    for attribute in ("timeout_after_mutation", "error_after_mutation"):
        agent, ctx, adapter = await prepared(tmp_path / attribute)
        setattr(adapter, attribute, True)
        before = _approved_source(ctx)

        outcome = await agent.revise(ctx, "Analyze test strength")

        mutation_report = load_mutation_report(ctx.workspace)
        assert outcome.commit is not None
        assert mutation_report.defect_proof is None
        assert any(item.outcome in ("timeout", "error") for item in mutation_report.results)
        assert _approved_source(ctx) == before


@pytest.mark.asyncio
async def test_mutation_probe_refuses_a_failed_baseline_and_preserves_evidence(
    tmp_path: Path,
) -> None:
    llm = ScriptedLLM([*scripts(), says(unknown_diagnosis(evidence="failed: failed"))])
    ctx = context(tmp_path, llm)
    ctx.adapter = RecordingAdapter(report("failed"))
    agent = TestAgent()
    drafted = await agent.draft(ctx)
    assert drafted.commit is not None
    mutation_file = ctx.workspace.root / MUTATION_FILE
    assert not mutation_file.exists()
    head = ctx.workspace.history(limit=1)[0].sha

    with pytest.raises(Exception, match="passing final full test run"):
        await agent.revise(ctx, "Analyze test strength")

    assert not mutation_file.exists()
    assert ctx.workspace.history(limit=1)[0].sha == head


@pytest.mark.asyncio
async def test_failed_restoration_omits_defect_proof_and_keeps_mutation_evidence(
    tmp_path: Path,
) -> None:
    agent, ctx, adapter = await prepared(tmp_path)
    adapter.fail_after_mutation = True
    adapter.fail_restoration = True
    before = _approved_source(ctx)

    outcome = await agent.revise(ctx, "Analyze test strength")

    report = load_mutation_report(ctx.workspace)
    assert outcome.commit is not None
    assert outcome.commit.files == [MUTATION_FILE]
    assert report.defect_proof is None
    assert any(item.outcome == "killed" for item in report.results)
    assert _approved_source(ctx) == before


def _mutated_lines(source: str) -> dict[str, list[str]]:
    approved = plan()
    found = candidate_mutations(approved, {"src/todo/service.py": source}, {})
    lines: dict[str, list[str]] = {}
    for item in found:
        ast.parse(item.mutated)  # every candidate must be a valid Python module
        lines.setdefault(item.operator, []).append(item.mutated.splitlines()[item.line - 1])
    return lines


def test_mutations_slice_utf8_byte_offsets_on_non_ascii_lines() -> None:
    source = (
        "class TaskService:\n"
        "    def add(self, name: str, x: int) -> int:\n"
        '        if name == "é" and x < 3:\n'
        '            return x + len("ü")\n'
        "        return 0\n"
    )

    lines = _mutated_lines(source)

    assert lines["negate-condition"] == ['        if not (name == "é" and x < 3):']
    assert lines["arithmetic-boundary"] == ['        if name == "é" and x <= 3:']
    assert "            return None" in lines["replace-return"]


def test_arithmetic_boundary_edits_the_comparison_not_a_shift_operator() -> None:
    source = (
        "class TaskService:\n"
        "    def add(self, x: int) -> int:\n"
        "        if x << 1 < 4:\n"
        "            return 1\n"
        "        return 2\n"
    )

    lines = _mutated_lines(source)

    assert lines["arithmetic-boundary"] == ["        if x << 1 <= 4:"]


@pytest.mark.asyncio
async def test_a_later_probe_without_a_kill_removes_the_earlier_defect_proof(
    tmp_path: Path,
) -> None:
    agent, ctx, adapter = await prepared(tmp_path)
    adapter.fail_after_mutation = True
    first = await agent.revise(ctx, "Analyze test strength")
    assert first.commit is not None and DEFECT_PROOF_FILE in first.commit.files
    assert (ctx.workspace.root / DEFECT_PROOF_FILE).is_file()

    adapter.fail_after_mutation = False
    second = await agent.revise(ctx, "Analyze test strength")

    report = load_mutation_report(ctx.workspace)
    assert second.commit is not None
    assert set(second.commit.files) == {MUTATION_FILE, DEFECT_PROOF_FILE}
    assert report.defect_proof is None
    assert not any(item.outcome == "killed" for item in report.results)
    assert not (ctx.workspace.root / DEFECT_PROOF_FILE).exists()
    assert ctx.workspace.uncommitted_changes() == []


@pytest.mark.asyncio
async def test_discussion_labels_mutation_evidence_for_another_suite_as_historical(
    tmp_path: Path,
) -> None:
    agent, ctx, adapter = await prepared(tmp_path)
    adapter.fail_after_mutation = True
    await agent.revise(ctx, "Analyze test strength")
    ctx.runner._llm._script.extend([says_text("Current answer."), says_text("Historical answer.")])

    await agent.discuss(ctx, "Which mutant was killed?")
    current_prompt = prompt(ctx.runner._llm, -1)
    path = "tests/unit/test_service.py"
    ctx.workspace.save(
        [FileChange(path=path, content=ctx.workspace.read(path) + "\n# later suite\n")],
        ctx.author,
        "A later suite change",
    )
    await agent.discuss(ctx, "Which mutant was killed?")
    stale_prompt = prompt(ctx.runner._llm, -1)

    assert "HISTORICAL, NOT CURRENT EVIDENCE" not in current_prompt
    assert "HISTORICAL, NOT CURRENT EVIDENCE" in stale_prompt


@pytest.mark.asyncio
async def test_tests_tab_labels_mutation_proof_for_another_suite_as_stale(
    tmp_path: Path,
) -> None:
    from aise.web.testing import testing_view

    agent, ctx, adapter = await prepared(tmp_path)
    adapter.fail_after_mutation = True
    await agent.revise(ctx, "Analyze test strength")
    current = testing_view(ctx.workspace)
    assert current.proof_patch is not None and not current.mutations_stale

    path = "tests/unit/test_service.py"
    ctx.workspace.save(
        [FileChange(path=path, content=ctx.workspace.read(path) + "\n# later suite\n")],
        ctx.author,
        "A later suite change",
    )
    stale = testing_view(ctx.workspace)

    assert stale.mutations and stale.mutations_stale
    assert stale.proof_patch is None and stale.proof_baseline is None
