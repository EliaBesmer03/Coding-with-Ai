import hashlib
from pathlib import Path

import pytest

from aise.adapters import TestReport
from aise.core import Completion, Message, ScriptedLLM
from aise.phases.codegen import ReplaceFile
from aise.phases.testing import (
    RunSequence,
    TestAgent,
    TestProposalPayload,
    TestRevision,
    TestScenario,
    canonical_sha256,
    fingerprint,
    load_run_sequence,
    load_test_plan,
)
from aise.phases.testing.diagnosis import DiagnosisDraft, DiagnosisOutput
from aise.phases.testing.render import MUTATION_FILE, REPORT_FILE, render_run
from aise.store import Author, FileChange
from aise.workflow import GateError, Phase, PhaseContext, ProposalOption, new_proposal

from ..codegen.conftest import REQUIREMENTS
from .test_agent_draft import context, generated_files, says
from .test_agent_failures import unknown_diagnosis
from .test_sandbox_flow import RecordingAdapter, report, scripts

CODE_AGENT = Author(kind="agent", name="code-agent")


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def says_text(text: str) -> Completion:
    return Completion(message=Message(role="assistant", content=text), model="scripted")


def strengthened_unit_test() -> str:
    return generated_files()[0].content.replace(
        'assert task.title == "Buy milk"',
        'assert task.title == "Buy milk"\n    assert task.id == 1',
    )


def revision(content: str | None = None) -> TestRevision:
    current = generated_files()[0].content
    return TestRevision(
        explanation="Strengthen the initial task-state check.",
        oracle_impact="Adds a state assertion supported by REQ-1.",
        trace_impact="Preserves the existing REQ-1 and UC-1 mappings.",
        affected_nodeids=["tests/unit/test_service.py::test_add_task"],
        edits=[
            ReplaceFile(
                path="tests/unit/test_service.py",
                content=content or strengthened_unit_test(),
                expected_sha256=digest(current),
            )
        ],
    )


class SequenceAdapter(RecordingAdapter):
    def __init__(self, results: list[TestReport]) -> None:
        super().__init__(results[0])
        self.results = list(results)

    async def run_tests(
        self,
        root: Path,
        select: list[str] | None = None,
        timeout_s: float = 300,
        *,
        branch_coverage: bool = False,
    ) -> TestReport:
        self.result = self.results.pop(0)
        return await super().run_tests(
            root,
            select,
            timeout_s,
            branch_coverage=branch_coverage,
        )


def selected_report(*, status: str = "passed") -> TestReport:
    full = report(status)
    selected = full.tests[:1]
    return full.model_copy(update={"tests": selected})


async def prepared_revision(
    tmp_path: Path,
    *,
    proposed: TestRevision | None = None,
    reports: list[TestReport] | None = None,
):
    reports = reports or [report()]
    # revise pre-checks the changed tests once (the same selection Accept runs first); a red
    # pre-check gets one automatic correction, here the same revision failing again
    precheck = reports[1] if len(reports) > 1 else selected_report()
    red = precheck.status != "passed"
    edits = [says(proposed or revision())] * (2 if red else 1)
    llm = ScriptedLLM([*scripts(), *edits])
    ctx = context(tmp_path, llm)
    adapter = SequenceAdapter([reports[0], precheck, *([precheck] if red else []), *reports[1:]])
    ctx.adapter = adapter
    agent = TestAgent()
    initial = await agent.draft(ctx)
    assert initial.commit is not None
    proposal = await agent.revise(ctx, "Strengthen the initial task-state test")
    assert proposal.proposal is not None
    return agent, ctx, adapter, proposal.proposal


@pytest.mark.asyncio
async def test_revision_proposal_previews_hash_guarded_test_change_without_writes(
    tmp_path: Path,
) -> None:
    agent, ctx, _, proposal = await prepared_revision(tmp_path)
    before_sha = proposal.base_sha
    before = generated_files()[0].content

    payload = TestProposalPayload.model_validate(proposal.options[0].payload)

    assert ctx.workspace.history(limit=1)[0].sha == before_sha
    assert ctx.workspace.read("tests/unit/test_service.py") == before
    assert ctx.workspace.uncommitted_changes() == []
    assert payload.revision.oracle_impact.startswith("Adds a state assertion")
    assert payload.revision.trace_impact.startswith("Preserves")
    assert payload.revision.affected_nodeids == ["tests/unit/test_service.py::test_add_task"]
    managed = {item.path: item for item in payload.plan.managed_files}
    assert managed["tests/unit/test_service.py"].sha256 == digest(strengthened_unit_test())
    assert agent.preview(ctx.workspace, proposal, 0) == [
        ("tests/unit/test_service.py", before, strengthened_unit_test())
    ]


@pytest.mark.asyncio
async def test_test_revision_accept_runs_selected_then_full_and_commits_once(
    tmp_path: Path,
) -> None:
    agent, ctx, adapter, proposal = await prepared_revision(
        tmp_path,
        reports=[report(), selected_report(), report()],
    )
    before = ctx.workspace.history(limit=1)[0].sha

    outcome = await agent.accept(ctx, proposal, 0)

    assert outcome.commit is not None and outcome.commit.sha != before
    assert outcome.commit.files == [
        "tests/aise-plan.json",
        "tests/aise-report.json",
        "tests/unit/test_service.py",
    ]
    assert len(adapter.calls) == 4  # draft, pre-check, selected, full
    assert adapter.calls[2][1] == ["tests/unit/test_service.py::test_add_task"]
    assert adapter.calls[3][1] is None
    assert all(call[2] is True for call in adapter.calls)
    plan = load_test_plan(ctx.workspace)
    sequence = load_run_sequence(ctx.workspace)
    assert sequence.trigger == "test_revision"
    assert sequence.trigger_commit_sha is None
    assert sequence.supersedes_report_sha256 is not None
    assert [run.kind for run in sequence.runs] == ["selected", "full"]
    assert sequence.runs[1].previous_run_id == sequence.runs[0].id
    assert sequence.final_full_run_id == sequence.runs[1].id
    assert all(run.source_commit_sha == before for run in sequence.runs)
    assert all(run.plan_sha256 == canonical_sha256(plan) for run in sequence.runs)
    current_tests = {
        item.path: ctx.workspace.read(item.path).encode() for item in plan.managed_files
    }
    assert all(run.tests_sha256 == fingerprint(current_tests) for run in sequence.runs)
    assert ctx.workspace.uncommitted_changes() == []


@pytest.mark.asyncio
async def test_test_revision_accept_rejects_stale_hash_and_preserves_newer_file(
    tmp_path: Path,
) -> None:
    agent, ctx, adapter, proposal = await prepared_revision(tmp_path)
    newer = generated_files()[0].content + "# developer change\n"
    commit = ctx.workspace.save(
        [FileChange(path="tests/unit/test_service.py", content=newer)],
        ctx.developer,
        "Developer test edit",
    )

    with pytest.raises(GateError, match=r"stale|hash|no longer applies"):
        await agent.accept(ctx, proposal, 0)

    assert ctx.workspace.history(limit=1)[0].sha == commit.sha
    assert ctx.workspace.read("tests/unit/test_service.py") == newer
    assert agent.preview(ctx.workspace, proposal, 0) == []
    assert len(adapter.calls) == 2  # draft and the pre-check; accept ran nothing


@pytest.mark.asyncio
async def test_test_revision_accept_rejects_stale_upstream_inputs_without_writes(
    tmp_path: Path,
) -> None:
    agent, ctx, adapter, proposal = await prepared_revision(tmp_path)
    commit = ctx.workspace.save_requirements(
        REQUIREMENTS,
        ctx.developer,
        "Clarify requirements after test proposal",
    )
    current = ctx.workspace.read("tests/unit/test_service.py")

    with pytest.raises(GateError, match=r"approved inputs|no longer matches|stale"):
        await agent.accept(ctx, proposal, 0)

    assert ctx.workspace.history(limit=1)[0].sha == commit.sha
    assert ctx.workspace.read("tests/unit/test_service.py") == current
    assert len(adapter.calls) == 2  # draft and the pre-check; accept ran nothing


@pytest.mark.asyncio
async def test_test_revision_accept_rejects_unsafe_payload_without_writes(
    tmp_path: Path,
) -> None:
    agent, ctx, adapter, proposal = await prepared_revision(tmp_path)
    payload = TestProposalPayload.model_validate(proposal.options[0].payload)
    unsafe = new_proposal(
        ctx.workspace,
        Phase.TESTS,
        "Unsafe test revision",
        [
            ProposalOption(
                title="Unsafe",
                payload={
                    **payload.model_dump(mode="json"),
                    "revision": {
                        **payload.revision.model_dump(mode="json"),
                        "edits": [
                            {
                                "op": "replace",
                                "path": "../escape.py",
                                "content": "bad\n",
                                "expected_sha256": "a" * 64,
                            }
                        ],
                    },
                },
            )
        ],
    )
    before = ctx.workspace.history(limit=1)[0].sha

    with pytest.raises(GateError, match="invalid proposal payload"):
        await agent.accept(ctx, unsafe, 0)

    assert ctx.workspace.history(limit=1)[0].sha == before
    assert not (ctx.workspace.root.parent / "escape.py").exists()
    assert len(adapter.calls) == 2  # draft and the pre-check; accept ran nothing


@pytest.mark.asyncio
async def test_test_revision_accept_preserves_every_file_when_selected_run_fails(
    tmp_path: Path,
) -> None:
    agent, ctx, adapter, proposal = await prepared_revision(
        tmp_path,
        reports=[report(), selected_report(status="failed")],
    )
    before = ctx.workspace.history(limit=1)[0].sha
    before_files = {
        path: ctx.workspace.read(path)
        for path in [
            "tests/unit/test_service.py",
            "tests/aise-plan.json",
            "tests/aise-report.json",
        ]
    }

    with pytest.raises(GateError, match="selected test revision run did not pass"):
        await agent.accept(ctx, proposal, 0)

    assert ctx.workspace.history(limit=1)[0].sha == before
    assert {path: ctx.workspace.read(path) for path in before_files} == before_files
    assert len(adapter.calls) == 4  # draft, pre-check, corrected pre-check, failing selected


@pytest.mark.asyncio
async def test_revision_proposal_rejects_weakened_oracle_without_writes(
    tmp_path: Path,
) -> None:
    current = generated_files()[0].content
    weakened = current.replace("    assert repository.get(task.id) == task\n", "")
    llm = ScriptedLLM([*scripts(), says(revision(weakened))])
    ctx = context(tmp_path, llm)
    ctx.adapter = RecordingAdapter(report())
    agent = TestAgent()
    initial = await agent.draft(ctx)
    assert initial.commit is not None
    before = ctx.workspace.history(limit=1)[0].sha

    with pytest.raises(GateError, match="oracle"):
        await agent.revise(ctx, "Remove the repository assertion")

    assert ctx.workspace.history(limit=1)[0].sha == before
    assert ctx.workspace.read("tests/unit/test_service.py") == current


@pytest.mark.asyncio
async def test_revision_keeps_its_other_changes_when_it_also_weakens_a_test(
    tmp_path: Path,
) -> None:
    """Group-chat e2e run (P7): one weakened test no longer discards the whole revision;
    aise restores that test and proposes the rest."""
    current = generated_files()[0].content
    weakened = '"""Unit tests of the task service."""\n' + current.replace(
        "    assert repository.get(task.id) == task\n", ""
    )
    _, _, _, proposal = await prepared_revision(tmp_path, proposed=revision(weakened))

    payload = TestProposalPayload.model_validate(proposal.options[0].payload)
    [edit] = payload.revision.edits
    assert isinstance(edit, ReplaceFile)
    assert edit.content.startswith('"""Unit tests of the task service."""')
    assert "    assert repository.get(task.id) == task\n" in edit.content
    assert "restored" in payload.revision.oracle_impact


def failing_report() -> TestReport:
    from .test_sandbox_flow import report

    return report("failed")


def product_diagnosis() -> DiagnosisOutput:
    return DiagnosisOutput(
        diagnoses=[
            DiagnosisDraft(
                group_id="GRP-1",
                classification="product_defect",
                explanation="The shared completion path leaves the task incomplete.",
                uncertainty="The implementation path is likely but not proven.",
                evidence=["failed: failed"],
                owner="code",
                summary="Correct task completion.",
                action="Preserve the public add/complete contract.",
                trace_refs=["REQ-1"],
            )
        ]
    )


class RerunAdapter(SequenceAdapter):
    """Records rerun selections but cannot alter the approved source tree."""

    def __init__(self, results: list[TestReport]) -> None:
        super().__init__(results)
        self.source_before: dict[str, bytes] = {}

    async def run_tests(
        self,
        root: Path,
        select: list[str] | None = None,
        timeout_s: float = 300,
        *,
        branch_coverage: bool = False,
    ) -> TestReport:
        self.source_before = {
            path.relative_to(root).as_posix(): path.read_bytes()
            for path in root.rglob("src/**/*.py")
            if path.is_file()
        }
        return await super().run_tests(root, select, timeout_s, branch_coverage=branch_coverage)


async def failed_evidence(tmp_path: Path) -> tuple[TestAgent, PhaseContext, RerunAdapter]:
    llm = ScriptedLLM([*scripts(), says(product_diagnosis())])
    ctx = context(tmp_path, llm)
    adapter = RerunAdapter([failing_report()])
    ctx.adapter = adapter
    agent = TestAgent()
    outcome = await agent.draft(ctx)
    assert outcome.commit is not None
    return agent, ctx, adapter


def approved_fix_commit(ctx: PhaseContext) -> str:
    from ..codegen.conftest import clean_files

    source = clean_files()
    source["src/todo/service.py"] = source["src/todo/service.py"].replace(
        "    # @trace -> UC-2, REQ-2\n    def complete",
        "    # @trace -> UC-2, REQ-2\n    # Preserve the completed state through storage.\n"
        "    def complete",
    )
    commit = ctx.workspace.save(
        [FileChange(path=path, content=content) for path, content in source.items()],
        CODE_AGENT,
        "Approved P4 product fix",
    )
    return commit.sha


@pytest.mark.asyncio
async def test_code_fix_handoff_renders_persisted_evidence_without_writing(
    tmp_path: Path,
) -> None:
    agent, ctx, _ = await failed_evidence(tmp_path)
    sequence = load_run_sequence(ctx.workspace)
    diagnosis = sequence.runs[0].diagnoses[0]
    before = ctx.workspace.history(limit=1)[0].sha

    instruction = agent.code_fix_instruction(ctx, diagnosis.id)

    assert instruction.startswith("Approved product fix requested from P5 testing evidence.")
    assert "REQ-1" in instruction and diagnosis.nodeids[0] in instruction
    assert "Preserve the public add/complete contract." in instruction
    assert ctx.workspace.history(limit=1)[0].sha == before
    assert ctx.workspace.uncommitted_changes() == []


@pytest.mark.asyncio
async def test_code_fix_handoff_refuses_stale_source_and_non_product_diagnoses(
    tmp_path: Path,
) -> None:
    agent, ctx, _ = await failed_evidence(tmp_path)
    sequence = load_run_sequence(ctx.workspace)
    diagnosis = sequence.runs[0].diagnoses[0]
    approved_fix_commit(ctx)

    with pytest.raises(GateError, match="stale"):
        agent.code_fix_instruction(ctx, diagnosis.id)
    with pytest.raises(GateError, match="no diagnosis"):
        agent.code_fix_instruction(ctx, "DIA-404")


@pytest.mark.asyncio
async def test_rerun_failed_selects_authenticated_failures_then_requires_full_pass(
    tmp_path: Path,
) -> None:
    agent, ctx, adapter = await failed_evidence(tmp_path)
    commit = approved_fix_commit(ctx)
    adapter.results = [selected_report(), report()]
    before = ctx.workspace.history(limit=1)[0].sha
    old_report = ctx.workspace.read("tests/aise-report.json")

    outcome = await agent.revise(ctx, "Re-run failed tests")

    sequence = load_run_sequence(ctx.workspace)
    assert outcome.commit is not None
    assert outcome.questions == []
    assert sequence.trigger == "code_fix"
    assert sequence.trigger_commit_sha == commit
    assert sequence.supersedes_report_sha256 == hashlib.sha256(old_report.encode()).hexdigest()
    assert [run.kind for run in sequence.runs] == ["selected", "full"]
    assert sequence.runs[0].selected_nodeids == ["tests/unit/test_service.py::test_add_task"]
    assert sequence.runs[1].previous_run_id == sequence.runs[0].id
    assert sequence.final_full_run_id == sequence.runs[1].id
    assert all(run.source_commit_sha == commit for run in sequence.runs)
    assert len({run.source_sha256 for run in sequence.runs}) == 1
    assert adapter.calls[-2][1] == sequence.runs[0].selected_nodeids
    assert adapter.calls[-1][1] is None
    assert ctx.workspace.history(limit=1)[0].sha != before


@pytest.mark.asyncio
async def test_rerun_failed_stops_after_failed_selection_without_claiming_success(
    tmp_path: Path,
) -> None:
    agent, ctx, adapter = await failed_evidence(tmp_path)
    approved_fix_commit(ctx)
    adapter.results = [selected_report(status="failed")]
    ctx.runner._llm._script.append(says(product_diagnosis()))

    outcome = await agent.revise(ctx, "Re-run failed tests")

    sequence = load_run_sequence(ctx.workspace)
    assert outcome.commit is not None and outcome.questions
    assert sequence.final_full_run_id is None
    assert [run.kind for run in sequence.runs] == ["selected"]
    assert len(adapter.calls) == 2
    assert sequence.runs[0].diagnoses


@pytest.mark.asyncio
async def test_rerun_failed_requires_a_code_commit_and_authenticated_test_report(
    tmp_path: Path,
) -> None:
    agent, ctx, _ = await failed_evidence(tmp_path)
    with pytest.raises(GateError, match="no approved code change"):
        await agent.revise(ctx, "Re-run failed tests")

    approved_fix_commit(ctx)
    report_path = "tests/aise-report.json"
    text = ctx.workspace.read(report_path)
    ctx.workspace.save(
        [FileChange(path=report_path, content=text + "\n")],
        ctx.developer,
        "Developer rewrote the test report",
    )
    with pytest.raises(GateError, match=r"report does not match|developer"):
        await agent.revise(ctx, "Re-run failed tests")


@pytest.mark.asyncio
async def test_rerun_binds_the_accepted_fix_commit_when_it_only_changes_pyproject(
    tmp_path: Path,
) -> None:
    agent, ctx, adapter = await failed_evidence(tmp_path)
    original_source_commit = ctx.workspace.history("src", limit=1)[0].sha
    pyproject = ctx.workspace.read("pyproject.toml")
    fix = ctx.workspace.save(
        [FileChange(path="pyproject.toml", content=pyproject + "# accepted P4 fix\n")],
        CODE_AGENT,
        "Approved P4 metadata fix",
    )
    adapter.results = [selected_report(), report()]

    outcome = await agent.revise(ctx, "Re-run failed tests")

    sequence = load_run_sequence(ctx.workspace)
    assert outcome.commit is not None and outcome.questions == []
    assert sequence.trigger_commit_sha == fix.sha
    assert fix.sha != original_source_commit
    assert all(run.source_commit_sha == fix.sha for run in sequence.runs)
    agent.validate_approval(ctx)


@pytest.mark.asyncio
async def test_rerun_refuses_a_newer_source_change_that_is_not_an_accepted_code_fix(
    tmp_path: Path,
) -> None:
    agent, ctx, adapter = await failed_evidence(tmp_path)
    approved_fix_commit(ctx)
    pyproject = ctx.workspace.read("pyproject.toml")
    hand_edit = ctx.workspace.save(
        [FileChange(path="pyproject.toml", content=pyproject + "# hand edit\n")],
        ctx.developer,
        "Developer edits product metadata",
    )
    adapter.results = [selected_report(), report()]

    with pytest.raises(GateError, match="not an accepted code-phase fix"):
        await agent.revise(ctx, "Re-run failed tests")

    assert ctx.workspace.history(limit=1)[0].sha == hand_edit.sha
    assert len(adapter.calls) == 1


@pytest.mark.asyncio
async def test_rerun_refuses_tests_and_plan_a_developer_edited_after_the_failed_run(
    tmp_path: Path,
) -> None:
    agent, ctx, adapter = await failed_evidence(tmp_path)
    plan = load_test_plan(ctx.workspace)
    path = "tests/unit/test_service.py"
    edited = ctx.workspace.read(path) + "\n# developer adjusted the failing test\n"
    from aise.phases.testing.render import PLAN_FILE, render_plan
    from aise.phases.testing.revision import refreshed_plan

    current = {item.path: ctx.workspace.read(item.path) for item in plan.managed_files}
    developer_plan = refreshed_plan(plan, {**current, path: edited})
    ctx.workspace.save(
        [
            FileChange(path=path, content=edited),
            FileChange(path=PLAN_FILE, content=render_plan(developer_plan)),
        ],
        ctx.developer,
        "Developer edits a failing test and its plan hash",
    )
    approved_fix_commit(ctx)
    before = ctx.workspace.history(limit=1)[0].sha
    adapter.results = [selected_report(), report()]

    with pytest.raises(GateError, match="developer"):
        await agent.revise(ctx, "Re-run failed tests")

    assert ctx.workspace.history(limit=1)[0].sha == before
    assert len(adapter.calls) == 1


@pytest.mark.asyncio
async def test_run_all_tests_appends_one_full_run_without_regenerating_tests(
    tmp_path: Path,
) -> None:
    ctx = context(tmp_path, ScriptedLLM(scripts()))
    adapter = SequenceAdapter([report(), report(), report()])
    ctx.adapter = adapter
    agent = TestAgent()
    drafted = await agent.draft(ctx)
    assert drafted.commit is not None
    model_calls = len(ctx.runner._llm.calls)  # type: ignore[attr-defined]
    before = ctx.workspace.read("tests/unit/test_service.py")

    outcome = await agent.revise(ctx, "Run all tests")

    sequence = load_run_sequence(ctx.workspace)
    assert outcome.commit is not None and outcome.questions == []
    # The plan bytes are unchanged, so git records only the report; that commit shape must
    # remain authenticatable evidence (C1).
    assert outcome.commit.files == [REPORT_FILE]
    assert [run.kind for run in sequence.runs] == ["full", "full"]
    assert sequence.final_full_run_id == sequence.runs[-1].id
    assert sequence.runs[-1].previous_run_id == sequence.runs[0].id
    assert sequence.trigger == "initial" and sequence.trigger_commit_sha is None
    assert sequence.runs[-1].source_commit_sha == sequence.runs[0].source_commit_sha
    assert len(ctx.runner._llm.calls) == model_calls  # type: ignore[attr-defined]
    assert ctx.workspace.read("tests/unit/test_service.py") == before
    assert adapter.calls[-1][1] is None
    assert ctx.workspace.uncommitted_changes() == []
    agent.validate_approval(ctx)

    again = await agent.revise(ctx, "Run all tests")

    assert again.commit is not None and again.commit.files == [REPORT_FILE]
    assert [run.id for run in load_run_sequence(ctx.workspace).runs] == [
        "RUN-1",
        "RUN-2",
        "RUN-3",
    ]
    agent.validate_approval(ctx)


@pytest.mark.asyncio
async def test_run_all_tests_persists_a_failure_without_claiming_final_success(
    tmp_path: Path,
) -> None:
    llm = ScriptedLLM([*scripts(), says(unknown_diagnosis(evidence="failed: failed"))])
    ctx = context(tmp_path, llm)
    ctx.adapter = SequenceAdapter([report(), report("failed")])
    agent = TestAgent()
    drafted = await agent.draft(ctx)
    assert drafted.commit is not None

    outcome = await agent.revise(ctx, "Run all tests")

    sequence = load_run_sequence(ctx.workspace)
    assert outcome.commit is not None and outcome.questions
    assert sequence.final_full_run_id is None
    assert [run.kind for run in sequence.runs] == ["full", "full"]
    assert sequence.runs[-1].diagnoses


@pytest.mark.asyncio
async def test_attempt_limit_rolls_over_once_and_authenticates_the_prior_evidence_commit(
    tmp_path: Path,
) -> None:
    ctx = context(tmp_path, ScriptedLLM(scripts()))
    ctx.adapter = SequenceAdapter([report(), report()])
    agent = TestAgent()
    drafted = await agent.draft(ctx)
    assert drafted.commit is not None
    first = load_run_sequence(ctx.workspace).runs[0]
    latest_source_commit = ctx.workspace.history("src", limit=1)[0].sha
    runs = [first]
    for index in range(2, 21):
        runs.append(
            first.model_copy(
                update={
                    "id": f"RUN-{index}",
                    "previous_run_id": runs[-1].id,
                    "started_at": runs[-1].finished_at,
                    "finished_at": runs[-1].finished_at,
                }
            )
        )
    full = RunSequence(
        id="SEQ-1",
        trigger="initial",
        trigger_commit_sha=None,
        runs=runs,
        final_full_run_id=runs[-1].id,
    )
    # The 20 attempts are real persisted, agent-committed evidence: nothing is patched out, so
    # the rollover must authenticate the prior report commit from git history.
    ctx.workspace.save(
        [FileChange(path=REPORT_FILE, content=render_run(full))],
        ctx.author,
        "Twenty linked attempts",
    )
    old_report = ctx.workspace.read(REPORT_FILE)

    rolled = await agent.revise(ctx, "Run all tests")

    sequence = load_run_sequence(ctx.workspace)
    assert rolled.commit is not None and rolled.questions == []
    assert sequence.id == "SEQ-2"
    assert sequence.trigger == "manual_rerun"
    assert sequence.supersedes_report_sha256 == hashlib.sha256(old_report.encode()).hexdigest()
    assert [run.id for run in sequence.runs] == ["RUN-1"]
    assert sequence.final_full_run_id == "RUN-1"

    assert rolled.commit.files == [REPORT_FILE]
    assert sequence.trigger_commit_sha == latest_source_commit
    assert sequence.runs[0].source_commit_sha == latest_source_commit
    agent.validate_approval(ctx)

    exhausted = full.model_copy(
        update={"trigger": "manual_rerun", "trigger_commit_sha": latest_source_commit}
    )
    ctx.workspace.save(
        [FileChange(path=REPORT_FILE, content=render_run(exhausted))],
        ctx.author,
        "Twenty reviewed rerun attempts",
    )
    before = ctx.workspace.history(limit=1)[0].sha
    with pytest.raises(GateError, match="reached 20 attempts"):
        await agent.revise(ctx, "Run all tests")
    assert ctx.workspace.history(limit=1)[0].sha == before


@pytest.mark.asyncio
async def test_discuss_is_read_only_bounded_and_redacts_secrets(tmp_path: Path) -> None:
    ctx = context(tmp_path, ScriptedLLM([*scripts(), says_text("The target is in fixture.py.")]))
    ctx.adapter = RecordingAdapter(report())
    agent = TestAgent()
    drafted = await agent.draft(ctx)
    assert drafted.commit is not None
    before = ctx.workspace.history(limit=1)[0].sha
    report_text = ctx.workspace.read(REPORT_FILE)

    answer = await agent.discuss(ctx, "Why does TST-1 exist?")

    assert answer == "The target is in fixture.py."
    sent = "\n".join(
        message.content or ""
        for message in ctx.runner._llm.calls[-1].messages  # type: ignore[attr-defined]
    )
    assert "Read-only question" in sent
    assert "TST-1" in sent
    assert "Add a task" in sent
    assert "src/todo/service.py" in sent
    assert "src/todo/cli.py" not in sent
    assert "PRIVATE INITIAL IDEA THAT MUST NEVER REACH TEST AGENTS" not in sent
    assert ctx.workspace.history(limit=1)[0].sha == before
    assert ctx.workspace.read(REPORT_FILE) == report_text
    assert not (ctx.workspace.root / MUTATION_FILE).exists()
    assert ctx.workspace.uncommitted_changes() == []


@pytest.mark.asyncio
async def test_discuss_model_failure_leaves_evidence_workspace_and_head_unchanged(
    tmp_path: Path,
) -> None:
    class FailingLLM(ScriptedLLM):
        async def complete(self, role, messages, tools=None):  # type: ignore[no-untyped-def]
            self.calls.append(type("Call", (), {"role": role, "messages": list(messages)})())
            raise RuntimeError("discussion provider unavailable")

    ctx = context(tmp_path, ScriptedLLM(scripts()))
    ctx.adapter = RecordingAdapter(report())
    agent = TestAgent()
    drafted = await agent.draft(ctx)
    assert drafted.commit is not None
    ctx.runner._llm = FailingLLM([])  # type: ignore[attr-defined]
    before = ctx.workspace.history(limit=1)[0].sha
    before_files = {path: ctx.workspace.read(path) for path in ctx.workspace.files()}

    with pytest.raises(RuntimeError, match="discussion provider unavailable"):
        await agent.discuss(ctx, "Why did this test fail?")

    assert ctx.workspace.history(limit=1)[0].sha == before
    assert {path: ctx.workspace.read(path) for path in ctx.workspace.files()} == before_files
    assert ctx.workspace.uncommitted_changes() == []


SECOND_TASK = "tests/unit/test_service.py::test_add_second_task"


def added_scenario() -> TestScenario:
    """A model-proposed scenario; trusted code replaces its placeholder ID."""
    return TestScenario.model_validate(
        {
            "id": "TST-999",
            "title": "Add a second task",
            "level": "unit",
            "automated": True,
            "requirements": ["REQ-1"],
            "acceptance": [{"requirement_id": "REQ-1", "criterion": 1}],
            "use_cases": ["UC-1"],
            "design_refs": ["sequence:add-task", "class:TaskService"],
            "code_targets": [{"path": "src/todo/service.py", "element": "TaskService.add"}],
            "arrange": ["An empty repository"],
            "action": "Add a second task.",
            "oracle": {
                "kind": "state",
                "expected": "The second task is returned and stored.",
                "sources": [{"kind": "artifact", "ref": "REQ-1"}],
            },
            "target_file": "tests/unit/test_service.py",
            "test_name": "test_add_second_task",
        }
    )


def adding_revision() -> TestRevision:
    current = generated_files()[0].content
    added = current + (
        "\n\n# @trace -> REQ-1, UC-1, sequence:add-task, class:TaskService\n"
        "def test_add_second_task() -> None:\n"
        "    repository = TaskRepository()\n"
        '    task = TaskService(repository).add("Buy bread")\n'
        '    assert task.title == "Buy bread"\n'
        "    assert repository.get(task.id) == task\n"
    )
    return TestRevision(
        explanation="Add a test for a second stored task.",
        oracle_impact="Adds a REQ-1 state oracle for another task title.",
        trace_impact="Adds scenario coverage for REQ-1 and UC-1.",
        affected_nodeids=["tests/unit/test_service.py::test_add_task", SECOND_TASK],
        edits=[
            ReplaceFile(
                path="tests/unit/test_service.py",
                content=added,
                expected_sha256=digest(current),
            )
        ],
        added_scenarios=[added_scenario()],
    )


def with_second_task(result: TestReport) -> TestReport:
    extra = result.tests[0].model_copy(update={"nodeid": SECOND_TASK})
    return result.model_copy(update={"tests": [*result.tests, extra]})


@pytest.mark.asyncio
async def test_test_revision_can_add_a_scenario_with_its_test_and_commits_it_once(
    tmp_path: Path,
) -> None:
    agent, ctx, adapter, proposal = await prepared_revision(
        tmp_path,
        proposed=adding_revision(),
        reports=[report(), with_second_task(selected_report()), with_second_task(report())],
    )
    payload = TestProposalPayload.model_validate(proposal.options[0].payload)
    [new] = [item for item in payload.plan.scenarios if item.test_name == "test_add_second_task"]

    assert new.id == "TST-4"
    assert len(payload.plan.scenarios) == 4
    assert load_test_plan(ctx.workspace).scenarios == [
        item for item in payload.plan.scenarios if item.id != "TST-4"
    ]
    assert agent.preview(ctx.workspace, proposal, 0)

    outcome = await agent.accept(ctx, proposal, 0)

    plan = load_test_plan(ctx.workspace)
    sequence = load_run_sequence(ctx.workspace)
    assert outcome.commit is not None
    assert plan == payload.plan
    assert adapter.calls[1][1] == sorted(["tests/unit/test_service.py::test_add_task", SECOND_TASK])
    assert [run.kind for run in sequence.runs] == ["selected", "full"]
    agent.validate_approval(ctx)


@pytest.mark.asyncio
async def test_test_revision_refuses_an_added_scenario_without_a_source_backed_oracle(
    tmp_path: Path,
) -> None:
    unsourced = adding_revision()
    scenario = unsourced.added_scenarios[0]
    dumped = scenario.model_dump(mode="json")
    dumped["oracle"]["sources"] = [{"kind": "artifact", "ref": "REQ-404"}]
    bad = TestScenario.model_validate(dumped)
    unsourced = unsourced.model_copy(update={"added_scenarios": [bad]})
    llm = ScriptedLLM([*scripts(), says(unsourced)])
    ctx = context(tmp_path, llm)
    ctx.adapter = RecordingAdapter(report())
    agent = TestAgent()
    assert (await agent.draft(ctx)).commit is not None
    before = ctx.workspace.history(limit=1)[0].sha

    with pytest.raises(GateError, match="test revision is invalid") as refused:
        await agent.revise(ctx, "Add a test for a second task")

    assert "TST-4" in str(refused.value) and "REQ-404" in str(refused.value)
    assert ctx.workspace.history(limit=1)[0].sha == before


@pytest.mark.asyncio
async def test_upstream_design_change_regenerates_the_suite_for_the_current_inputs(
    tmp_path: Path,
) -> None:
    """Found in the P1-P7 walkthrough: after a design change P5 had no way forward."""
    from aise.phases.design.model import load_model, model_text
    from aise.phases.testing import load_test_plan
    from aise.phases.testing.agent import _approved_inputs

    ctx = context(tmp_path, ScriptedLLM([*scripts(), *scripts()]))
    ctx.adapter = SequenceAdapter([report(), report()])
    agent = TestAgent()
    await agent.draft(ctx)
    obsolete = "tests/unit/test_obsolete.py"
    ctx.workspace.save(
        [FileChange(path=obsolete, content="def test_old() -> None:\n    pass\n")],
        Author(kind="developer", name="Eli"),
        "an old hand-written test",
    )
    design = load_model(ctx.workspace)
    assert design is not None
    design.decisions[0].consequences += " Revised."
    ctx.workspace.save(
        [FileChange(path="design/design.json", content=model_text(design))],
        Author(kind="developer", name="Eli"),
        "design change",
    )

    with pytest.raises(GateError, match="Regenerate tests"):
        await agent.revise(ctx, "Run all tests")
    outcome = await agent.revise(ctx, "Regenerate tests")

    assert outcome.commit is not None and outcome.questions == []
    assert obsolete in outcome.commit.files
    assert obsolete not in ctx.workspace.files()
    assert load_test_plan(ctx.workspace).inputs == _approved_inputs(ctx).fingerprints
    agent.validate_approval(ctx)


@pytest.mark.asyncio
async def test_run_all_tests_after_a_passing_source_only_change(tmp_path: Path) -> None:
    """Found in the P1-P7 walkthrough: after a code change with green tests, no test action
    could run the unchanged suite against the new code ('plan is stale')."""
    from aise.phases.testing import load_test_plan
    from aise.phases.testing.agent import _approved_inputs

    ctx = context(tmp_path, ScriptedLLM(scripts()))
    ctx.adapter = SequenceAdapter([report(), report()])
    agent = TestAgent()
    await agent.draft(ctx)
    calls = len(ctx.runner._llm.calls)  # type: ignore[attr-defined]
    service = ctx.workspace.read("src/todo/service.py")
    ctx.workspace.save(
        [FileChange(path="src/todo/service.py", content=service + "\n# a reviewed refactoring\n")],
        Author(kind="agent", name="code-agent"),
        "accepted code change",
    )

    outcome = await agent.revise(ctx, "Run all tests")

    assert outcome.questions == [] and outcome.commit is not None
    assert sorted(outcome.commit.files) == ["tests/aise-plan.json", "tests/aise-report.json"]
    assert load_test_plan(ctx.workspace).inputs == _approved_inputs(ctx).fingerprints
    assert len(ctx.runner._llm.calls) == calls  # the unchanged suite ran; no model call
    sequence = load_run_sequence(ctx.workspace)
    assert sequence.trigger == "manual_rerun" and sequence.final_full_run_id == "RUN-1"
    agent.validate_approval(ctx)


@pytest.mark.asyncio
async def test_a_test_revision_after_a_source_only_change_rebinds_the_plan(
    tmp_path: Path,
) -> None:
    """Found in the expenses walkthrough: after an accepted code fix, revising a test
    ('expect food, not Food') failed with 'the current test plan is stale', and the
    suggested 'Regenerate tests' hit the same check, so a test defect could no longer be
    fixed. A source-only change keeps the plan, so the revision rebinds it, as Run all does."""
    from aise.phases.testing.agent import _approved_inputs

    llm = ScriptedLLM([*scripts(), says(revision())])
    ctx = context(tmp_path, llm)
    ctx.adapter = SequenceAdapter([report(), selected_report(), selected_report(), report()])
    agent = TestAgent()
    await agent.draft(ctx)
    service = ctx.workspace.read("src/todo/service.py")
    ctx.workspace.save(
        [FileChange(path="src/todo/service.py", content=service + "\n# an accepted code fix\n")],
        CODE_AGENT,
        "accepted code change",
    )

    proposed = await agent.revise(ctx, "Strengthen the initial task-state test")
    assert proposed.proposal is not None
    # the UI shows the diff from the preview; an empty preview reads "no longer applies"
    assert [path for path, _, _ in agent.preview(ctx.workspace, proposed.proposal, 0)] == [
        "tests/unit/test_service.py"
    ]
    accepted = await agent.accept(ctx, proposed.proposal, 0)

    assert accepted.commit is not None
    assert load_test_plan(ctx.workspace).inputs == _approved_inputs(ctx).fingerprints
    assert ctx.workspace.read("tests/unit/test_service.py") == strengthened_unit_test()
    assert load_run_sequence(ctx.workspace).final_full_run_id is not None


@pytest.mark.asyncio
async def test_a_proposal_says_before_accept_that_its_tests_still_fail(tmp_path: Path) -> None:
    """Found in the expenses walkthrough: a red test proposal was only discovered at Accept
    ('selected test revision run did not pass'); the proposal now carries a pre-check."""
    _, ctx, _, failing = await prepared_revision(
        tmp_path, reports=[report(), selected_report(status="failed")]
    )
    _, _, _, passing = await prepared_revision(tmp_path / "ok")

    assert "do NOT pass yet" in failing.summary
    assert "Still failing:" in failing.summary
    assert "do NOT pass yet" in failing.options[0].impact_text
    assert "changed test(s) pass" in passing.summary
    assert ctx.workspace.uncommitted_changes() == []


@pytest.mark.asyncio
async def test_revise_without_a_saved_plan_drafts_the_suite_again(tmp_path: Path) -> None:
    """Found in the habit-tracker walkthrough: P5's first draft stopped on its own checks, so no
    plan was saved, and answering or revising could only fail ('no test plan'). A revision
    with nothing saved yet runs the draft again."""
    llm = ScriptedLLM([*scripts()])
    ctx = context(tmp_path, llm)
    ctx.adapter = RecordingAdapter(report())

    outcome = await TestAgent().revise(ctx, "Generate the tests again from the approved inputs.")

    assert outcome.commit is not None
    assert ctx.workspace.read("tests/unit/test_service.py") == generated_files()[0].content


@pytest.mark.asyncio
async def test_aise_computes_the_affected_tests_instead_of_trusting_the_model(
    tmp_path: Path,
) -> None:
    """Found in the habit-tracker walkthrough: three revisions failed with 'affected node IDs
    do not match its edited files' because the model listed only the tests it changed. aise
    already computes the affected tests itself (every test in an edited file), so it uses that."""
    incomplete = revision().model_copy(update={"affected_nodeids": []})

    _, _, _, proposal = await prepared_revision(tmp_path, proposed=incomplete)

    payload = TestProposalPayload.model_validate(proposal.options[0].payload)
    assert payload.revision.affected_nodeids == ["tests/unit/test_service.py::test_add_task"]


@pytest.mark.asyncio
async def test_a_red_pre_check_gets_one_automatic_correction(tmp_path: Path) -> None:
    """Found in the habit-tracker walkthrough: a proposal came with 'do NOT pass yet' and the
    developer had to find the red test, discard and describe it again. aise now sends the
    exact failures back to the editor once and shows the corrected proposal."""
    llm = ScriptedLLM([*scripts(), says(revision()), says(revision())])
    ctx = context(tmp_path, llm)
    ctx.adapter = SequenceAdapter([report(), selected_report(status="failed"), selected_report()])
    agent = TestAgent()
    await agent.draft(ctx)

    outcome = await agent.revise(ctx, "Strengthen the initial task-state test")

    correction = llm.calls[-1].messages[-1].content or ""
    assert "failed aise's check of the changed tests" in correction
    assert "tests/unit/test_service.py::test_add_task" in correction
    assert outcome.proposal is not None
    assert "changed test(s) pass (after one automatic correction)" in outcome.summary


@pytest.mark.asyncio
async def test_a_revision_that_would_crash_is_corrected_before_any_run(tmp_path: Path) -> None:
    """Found in the habit-tracker walkthrough: the suite called `HabitRepository()` without
    its required path and every affected test failed in setup. The edited files are now
    type-checked against the product source first; the crash goes to the one correction
    without a test run (the adapter here has no report for one)."""
    crashing = revision(
        strengthened_unit_test().replace("TaskService(repository)", "TaskService()")
    )
    llm = ScriptedLLM([*scripts(), says(crashing), says(revision())])
    ctx = context(tmp_path, llm)
    ctx.adapter = SequenceAdapter([report(), selected_report()])
    agent = TestAgent()
    await agent.draft(ctx)

    outcome = await agent.revise(ctx, "Strengthen the initial task-state test")

    correction = llm.calls[-1].messages[-1].content or ""
    assert "Type check of the changed tests" in correction
    assert 'Missing positional argument "repository"' in correction
    assert outcome.proposal is not None
    assert "(after one automatic correction)" in outcome.summary


def integration_failing() -> TestReport:
    passed = report()
    tests = [
        case.model_copy(update={"outcome": "failed", "message": "failed"})
        if case.nodeid.startswith("tests/integration/")
        else case
        for case in passed.tests
    ]
    return passed.model_copy(update={"status": "failed", "tests": tests})


@pytest.mark.asyncio
async def test_a_correct_test_fix_is_accepted_while_older_failures_remain(
    tmp_path: Path,
) -> None:
    """Found in the tic-tac-toe walkthrough: the fix for ten broken tests passed its own run,
    but Accept demanded a green full suite while three product defects were still open, so it
    was refused three times; fixing the code first left the ten broken tests red. Accept now
    needs the changed tests green and no failure that was not there before."""
    diagnosis = unknown_diagnosis(evidence="failed: failed")
    llm = ScriptedLLM([*scripts(), says(diagnosis), says(revision()), says(diagnosis)])
    ctx = context(tmp_path, llm)
    ctx.adapter = SequenceAdapter(
        [integration_failing(), selected_report(), selected_report(), integration_failing()]
    )
    agent = TestAgent()
    await agent.draft(ctx)
    proposal = (await agent.revise(ctx, "Strengthen the initial task-state test")).proposal
    assert proposal is not None

    outcome = await agent.accept(ctx, proposal, 0)

    assert outcome.commit is not None
    assert "still fail" in outcome.summary
    sequence = load_run_sequence(ctx.workspace)
    assert sequence.final_full_run_id is None  # never a final success while tests fail
    assert sequence.runs[-1].diagnoses  # the remaining failure keeps its diagnosis
    assert ctx.workspace.read("tests/unit/test_service.py") == strengthened_unit_test()


@pytest.mark.asyncio
async def test_a_test_fix_that_breaks_another_test_is_refused(tmp_path: Path) -> None:
    # the newly failing test passes without the revision: the revision broke it
    agent, ctx, _, proposal = await prepared_revision(
        tmp_path,
        reports=[report(), selected_report(), integration_failing(), report()],
    )
    before = ctx.workspace.history(limit=1)[0].sha

    with pytest.raises(GateError, match="full test revision run did not pass"):
        await agent.accept(ctx, proposal, 0)

    assert ctx.workspace.history(limit=1)[0].sha == before


@pytest.mark.asyncio
async def test_a_failure_the_revision_did_not_cause_does_not_block_it(tmp_path: Path) -> None:
    """Group-chat e2e run (P7): a code change made eight untouched tests fail (a repository
    now wrote SQLite into the read-only working directory). They had not run since, so the
    last run did not list them, and Accept of an unrelated, correct test fix was refused as
    if it had broken them. A test that fails without the revision too was not broken by it."""
    agent, ctx, _, proposal = await prepared_revision(
        tmp_path,
        reports=[report(), selected_report(), integration_failing(), integration_failing()],
    )

    outcome = await agent.accept(ctx, proposal, 0)

    assert outcome.commit is not None
    assert "still fail" in outcome.summary
    assert ctx.workspace.read("tests/unit/test_service.py") == strengthened_unit_test()
    assert load_run_sequence(ctx.workspace).final_full_run_id is None


def product_defect_diagnosis() -> DiagnosisOutput:
    return DiagnosisOutput(
        diagnoses=[
            DiagnosisDraft(
                group_id="GRP-1",
                classification="product_defect",
                explanation="The product returns the wrong value.",
                uncertainty="Low.",
                evidence=["failed: failed"],
                owner="code",
                summary="Fix the product.",
                action="Correct the implementation.",
            )
        ]
    )


@pytest.mark.asyncio
async def test_a_known_product_defect_in_the_same_file_does_not_block_a_test_fix(
    tmp_path: Path,
) -> None:
    """Found in the tic-tac-toe walkthrough: the fix of a broken test was refused by its
    pre-check because another test in the same file still failed on a diagnosed product
    defect (to be fixed through Send to code). Known product failures may stay red; anything
    that passed before must still pass."""
    unit_failing = report().model_copy(update={"status": "failed"})
    unit_failing = unit_failing.model_copy(
        update={
            "tests": [
                case.model_copy(update={"outcome": "failed", "message": "failed"})
                if case.nodeid.startswith("tests/unit/")
                else case
                for case in unit_failing.tests
            ]
        }
    )
    selected_failing = selected_report(status="failed")
    selected_failing = selected_failing.model_copy(
        update={
            "tests": [
                case.model_copy(update={"outcome": "failed", "message": "failed"})
                for case in selected_failing.tests
            ]
        }
    )
    llm = ScriptedLLM(
        [
            *scripts(),
            says(product_defect_diagnosis()),
            says(revision()),
            says(product_defect_diagnosis()),
        ]
    )
    ctx = context(tmp_path, llm)
    ctx.adapter = SequenceAdapter([unit_failing, selected_failing, selected_failing, unit_failing])
    agent = TestAgent()
    await agent.draft(ctx)

    proposed = await agent.revise(ctx, "Strengthen the initial task-state test")
    assert proposed.proposal is not None
    assert "do NOT pass" not in proposed.summary
    outcome = await agent.accept(ctx, proposed.proposal, 0)

    assert outcome.commit is not None
    assert "still fail" in outcome.summary


def changed_design(ctx: PhaseContext) -> None:
    from aise.phases.design.model import DESIGN_FILE, Decision, load_model, model_text
    from aise.phases.design.render import render as render_design

    design = load_model(ctx.workspace)
    assert design is not None
    design.decisions.append(
        Decision(
            id="D-99",
            title="Keep tasks in memory",
            context="c",
            decision="d",
            alternatives=["a"],
            consequences="q",
        )
    )
    files = {DESIGN_FILE: model_text(design), **render_design(design)}
    ctx.workspace.save(
        [FileChange(path=path, content=text) for path, text in files.items()],
        Author(kind="developer", name="Ada"),
        "design change",
    )


@pytest.mark.parametrize(
    "request_text",
    [
        "Run all tests",
        "Update the tests so that it follows the approved change in the design "
        "(design/design.json). Keep everything else as it is.",
    ],
)
@pytest.mark.asyncio
async def test_after_a_design_change_the_existing_suite_runs_instead_of_a_new_one(
    tmp_path: Path, request_text: str
) -> None:
    """Found in the tic-tac-toe walkthrough: one design change made the whole test plan stale;
    'Run all tests' was refused and the only way on regenerated all 61 tests (15-25 min) and
    lost every earlier test fix. The existing suite is now rebound to the changed inputs and
    run once; it is regenerated only when it no longer fits."""
    llm = ScriptedLLM([*scripts()])
    ctx = context(tmp_path, llm)
    ctx.adapter = SequenceAdapter([report(), report()])
    agent = TestAgent()
    await agent.draft(ctx)
    calls = len(llm.calls)
    changed_design(ctx)

    outcome = await agent.revise(ctx, request_text)

    assert outcome.commit is not None
    assert len(llm.calls) == calls  # no model call: the suite was not regenerated
    plan = load_test_plan(ctx.workspace)
    assert plan.inputs.design_sha256 != ""
    assert load_run_sequence(ctx.workspace).final_full_run_id is not None


def test_a_code_target_that_no_longer_exists_falls_back_to_its_class() -> None:
    from aise.phases.testing.agent import _retargeted_plan

    from .conftest import approved_inputs, valid_plan

    *_, code, expected = approved_inputs()
    plan = valid_plan(expected)
    target = plan.scenarios[0].code_targets[0]
    cls = target.element.split(".", 1)[0]
    plan.scenarios[0].code_targets[0] = target.model_copy(update={"element": f"{cls}.renamed"})

    retargeted = _retargeted_plan(plan, code)

    assert retargeted is not None
    assert retargeted.scenarios[0].code_targets[0].element == cls


@pytest.mark.asyncio
async def test_rerun_failed_after_a_collection_failure_runs_the_whole_suite(
    tmp_path: Path,
) -> None:
    """Found in the end-to-end run: a test module failed to import (the code opened a database
    at import time); after the code fix 'Run the failing tests again' was refused with 'no
    recorded failed test maps to the current approved plan', because a collection failure is
    a module, not a planned test. It now runs the whole suite instead."""
    from aise.adapters import TestCase

    broken = report("failed")
    module = TestCase(
        nodeid="tests/integration/test_service.py::tests.integration.test_service",
        file="tests/integration/test_service.py",
        line=None,
        outcome="error",
        duration_s=0.0,
        message="collection failure",
    )
    broken = broken.model_copy(
        update={"tests": [module, *[t for t in broken.tests if "integration" not in t.nodeid]]}
    )
    broken = broken.model_copy(
        update={
            "tests": [
                t.model_copy(update={"outcome": "passed", "message": None})
                if t.nodeid.startswith("tests/unit/")
                else t
                for t in broken.tests
            ]
        }
    )
    llm = ScriptedLLM([*scripts(), says(unknown_diagnosis(evidence="error: collection failure"))])
    ctx = context(tmp_path, llm)
    ctx.adapter = SequenceAdapter([broken, report()])
    agent = TestAgent()
    await agent.draft(ctx)
    service = ctx.workspace.read("src/todo/service.py")
    ctx.workspace.save(
        [FileChange(path="src/todo/service.py", content=service + "\n# fixed\n")],
        Author(kind="agent", name="code-agent"),
        "code proposal accepted",
    )

    outcome = await agent.revise(ctx, "Re-run failed tests")

    assert outcome.commit is not None
    assert load_run_sequence(ctx.workspace).final_full_run_id is not None
