"""Real workflow integration: P5 generation, revision, handoff and approval."""

import hashlib
from pathlib import Path

import pytest

from aise.core import AgentRunner, Completion, ScriptedLLM
from aise.phases.codegen import (
    CodeAgent,
    CodeRevision,
    ReplaceFile,
    RevisionDecision,
    render_pyproject,
    render_readme,
)
from aise.phases.design.model import DESIGN_FILE, model_text
from aise.phases.design.render import render as render_design
from aise.phases.testing import TestAgent, load_run_sequence
from aise.phases.testing.render import MUTATION_FILE, REPORT_FILE, render_run
from aise.store import Author, FileChange, Workspace
from aise.workflow import GateError, Phase, PhaseContext, PhaseOutcome, Status, Workflow

from ..codegen.conftest import REQUIREMENTS, clean_files, todo_model, todo_plan
from .test_agent_draft import says
from .test_agent_revise import product_diagnosis, revision, says_text
from .test_sandbox_flow import RecordingAdapter, report, scripts

DEVELOPER = Author(kind="developer", name="Eli", email="eli@example.org")
AGENT = Author(kind="agent", name="test-agent")


class AbsentAgent:
    """A placeholder for already-approved phases; it must not be called during P5."""

    def __init__(self, phase: Phase) -> None:
        self.phase = phase

    async def draft(self, ctx: PhaseContext) -> PhaseOutcome:
        raise AssertionError(f"{self.phase} draft must not run during P5")

    async def revise(self, ctx: PhaseContext, instruction: str) -> PhaseOutcome:
        raise AssertionError(f"{self.phase} revise must not run during P5")

    async def discuss(self, ctx: PhaseContext, message: str) -> str:
        raise AssertionError(f"{self.phase} discuss must not run during P5")


def seeded_workspace(path: Path) -> Workspace:
    workspace = Workspace.create(path, name="Todo", description="A todo app.")
    workspace.save_requirements(REQUIREMENTS, AGENT, "approved requirements")
    design = todo_model()
    views = render_design(design)
    code_plan = todo_plan()
    files = {
        **clean_files(),
        "pyproject.toml": render_pyproject(code_plan),
        "README.md": render_readme(code_plan, []),
        DESIGN_FILE: model_text(design),
        **views,
    }
    workspace.save(
        [FileChange(path=path, content=content) for path, content in sorted(files.items())],
        AGENT,
        "approved code",
    )
    return workspace


def p5_workflow(
    path: Path,
    *,
    agent: TestAgent,
    llm: ScriptedLLM,
    adapter: RecordingAdapter,
) -> Workflow:
    workflow = Workflow(
        seeded_workspace(path),
        agents={
            Phase.REQUIREMENTS: AbsentAgent(Phase.REQUIREMENTS),
            Phase.DESIGN: AbsentAgent(Phase.DESIGN),
            Phase.CODE: CodeAgent(),
            Phase.TESTS: agent,
        },
        runner=AgentRunner(llm),
        adapter=adapter,
        developer=DEVELOPER,
    )
    head = workflow.workspace.history(limit=1)[0].sha
    for phase in (Phase.REQUIREMENTS, Phase.DESIGN, Phase.CODE):
        state = workflow.state.phases[phase]
        state.status = Status.APPROVED
        state.approved_sha = head
        state.approved_by = DEVELOPER.name
    workflow.state.last_seen_sha = head
    return workflow


class SelectingAdapter(RecordingAdapter):
    """Match the real adapter: a selected run contains exactly the requested cases."""

    async def run_tests(
        self,
        root: Path,
        select: list[str] | None = None,
        timeout_s: float = 300,
        *,
        branch_coverage: bool = False,
    ):
        result = await super().run_tests(root, select, timeout_s, branch_coverage=branch_coverage)
        if select is None:
            return result
        return result.model_copy(
            update={"tests": [case for case in result.tests if case.nodeid in select]}
        )


async def drafted_workflow(
    path: Path,
    *,
    final: str = "passed",
    extra: list[Completion] | None = None,
) -> tuple[Workflow, TestAgent, RecordingAdapter]:
    llm = ScriptedLLM([*scripts(), *(extra or [])])
    agent = TestAgent()
    adapter = SelectingAdapter(report(final))
    workflow = p5_workflow(path, agent=agent, llm=llm, adapter=adapter)
    outcome = await workflow.start(Phase.TESTS)
    assert outcome.commit is not None
    return workflow, agent, adapter


async def test_real_workflow_revision_selected_then_full_and_approval(
    tmp_path: Path,
) -> None:
    workflow, _, adapter = await drafted_workflow(tmp_path / "todo", extra=[says(revision())])
    old_sequence = load_run_sequence(workflow.workspace)
    initial_test = workflow.workspace.read("tests/unit/test_service.py")
    adapter.result = report()
    adapter.calls.clear()

    proposal = await workflow.revise(Phase.TESTS, "Strengthen the initial state assertion")
    assert proposal.proposal is not None
    assert load_run_sequence(workflow.workspace) == old_sequence
    assert workflow.workspace.read("tests/unit/test_service.py") == initial_test

    accepted = await workflow.accept_proposal(Phase.TESTS, 0)
    approved = await workflow.approve(Phase.TESTS)
    sequence = load_run_sequence(workflow.workspace)

    assert accepted.commit is not None
    assert [run.kind for run in sequence.runs] == ["selected", "full"]
    assert sequence.final_full_run_id == sequence.runs[-1].id
    assert adapter.calls[-2][1] == ["tests/unit/test_service.py::test_add_task"]
    assert adapter.calls[-1][1] is None
    assert approved.reason.startswith("Approve tests")
    assert workflow.status().phases[Phase.TESTS].status is Status.APPROVED
    assert (
        sequence.supersedes_report_sha256
        == hashlib.sha256(render_run(old_sequence).encode()).hexdigest()
    )
    assert workflow.workspace.uncommitted_changes() == []


async def failed_workflow_with_scripted_p4_fix(
    tmp_path: Path,
) -> tuple[Workflow, RecordingAdapter, str]:
    """A failed P5 draft with a product diagnosis and a scripted P4 revision for its fix."""
    workflow, _, adapter = await drafted_workflow(
        tmp_path / "todo", final="failed", extra=[says(product_diagnosis())]
    )
    sequence = load_run_sequence(workflow.workspace)
    diagnosis_id = sequence.runs[0].diagnoses[0].id
    service = workflow.workspace.read("src/todo/service.py")
    revised_service = service.replace(
        "def complete(self, task_id: int) -> None:",
        "def complete(self, task_id: int) -> None:\n"
        "        # Preserve the approved state transition.",
    )
    workflow.runner._llm._script.extend(  # type: ignore[attr-defined]
        [
            says(
                RevisionDecision(
                    decision=CodeRevision(
                        explanation="Apply the product fix requested by P5.",
                        impact="Preserves the public contract and repairs completion.",
                        plan=todo_plan(),
                        edits=[
                            ReplaceFile(
                                path="src/todo/service.py",
                                content=revised_service,
                                expected_sha256=hashlib.sha256(service.encode()).hexdigest(),
                            )
                        ],
                    )
                )
            ),
            says(__import__("aise.phases.codegen.agent", fromlist=["CodeReview"]).CodeReview()),
            says(__import__("aise.phases.codegen.agent", fromlist=["CodeReview"]).CodeReview()),
        ]
    )
    return workflow, adapter, diagnosis_id


async def test_real_workflow_send_to_code_runs_p4_with_persisted_evidence(
    tmp_path: Path,
) -> None:
    workflow, _, diagnosis_id = await failed_workflow_with_scripted_p4_fix(tmp_path)
    sequence = load_run_sequence(workflow.workspace)
    source_before = {
        path: workflow.workspace.read(path)
        for path in workflow.workspace.files()
        if path.startswith("src/")
    }

    outcome = await workflow.send_to_code(diagnosis_id)

    assert outcome.proposal is not None
    assert outcome.commit is None
    assert workflow.workspace.history(limit=1)[0].sha != sequence.runs[0].source_commit_sha
    assert {
        path: workflow.workspace.read(path)
        for path in workflow.workspace.files()
        if path.startswith("src/")
    } == source_before
    conversation = workflow.conversations.read(Phase.CODE)
    assert any(diagnosis_id in item.content for item in conversation)


async def test_only_the_developer_boundary_enables_handoff_and_approval(
    tmp_path: Path,
) -> None:
    workflow, agent, _ = await drafted_workflow(
        tmp_path / "todo", final="failed", extra=[says(product_diagnosis())]
    )
    diagnosis_id = load_run_sequence(workflow.workspace).runs[0].diagnoses[0].id
    with pytest.raises(GateError, match="approved"):
        await workflow.approve(Phase.TESTS)
    with pytest.raises(GateError, match=r"no diagnosis|code has nothing"):
        await workflow.send_to_code("DIA-404")

    assert diagnosis_id

    # The workflow API exposes no approval or acceptance method through the orchestrator.
    assert not hasattr(agent, "approve")
    assert not hasattr(agent, "send_to_code")
    assert workflow.status().phases[Phase.TESTS].status is Status.NEEDS_INPUT


async def test_restart_preserves_evidence_and_rejects_a_developer_report_rewrite(
    tmp_path: Path,
) -> None:
    workflow, _, _ = await drafted_workflow(tmp_path / "todo")
    sequence = load_run_sequence(workflow.workspace)
    reopened = Workflow.open(
        workflow.workspace.root,
        agents={phase: TestAgent() for phase in Phase},
        runner=AgentRunner(ScriptedLLM([])),
        adapter=SelectingAdapter(report()),
        developer=DEVELOPER,
    )
    assert load_run_sequence(reopened.workspace) == sequence

    reopened.workspace.save(
        [FileChange(path=REPORT_FILE, content=render_run(sequence) + "\n")],
        DEVELOPER,
        "Developer rewrites test evidence",
    )
    with pytest.raises(GateError, match=r"developer|invalid|stale|match"):
        TestAgent().validate_approval(reopened._context(Phase.TESTS))


def commits_since(workflow: Workflow, sha: str) -> int:
    history = workflow.workspace.history(limit=500)
    return next(index for index, commit in enumerate(history) if commit.sha == sha)


async def test_real_workflow_run_all_twice_analyze_then_approve(tmp_path: Path) -> None:
    workflow, _, adapter = await drafted_workflow(tmp_path / "todo")

    first = await workflow.revise(Phase.TESTS, "Run all tests")
    second = await workflow.revise(Phase.TESTS, "Run all tests")
    analyzed = await workflow.revise(Phase.TESTS, "Analyze test strength")
    # Persisted mutation evidence quotes traced source; it must not block later P5 actions.
    after_probe = await workflow.revise(Phase.TESTS, "Run all tests")
    approved = await workflow.approve(Phase.TESTS)

    # Unchanged plan bytes: git records only the report, and that evidence still authenticates.
    assert first.commit is not None and first.commit.files == [REPORT_FILE]
    assert second.commit is not None and second.commit.files == [REPORT_FILE]
    assert analyzed.commit is not None and MUTATION_FILE in analyzed.commit.files
    sequence = load_run_sequence(workflow.workspace)
    assert after_probe.commit is not None and after_probe.questions == []
    assert [run.id for run in sequence.runs] == ["RUN-1", "RUN-2", "RUN-3", "RUN-4"]
    assert sequence.final_full_run_id == "RUN-4"
    assert approved.reason.startswith("Approve tests")
    assert workflow.status().phases[Phase.TESTS].status is Status.APPROVED
    assert adapter.calls


async def test_real_workflow_approves_after_more_than_ten_workflow_state_commits(
    tmp_path: Path,
) -> None:
    answers = [says_text(f"Scenario answer {index}.") for index in range(12)]
    workflow, _, _ = await drafted_workflow(tmp_path / "todo", extra=answers)
    report_commit = workflow.workspace.history(REPORT_FILE, limit=1)[0].sha

    for index in range(12):
        await workflow.ask(Phase.TESTS, f"Why does scenario {index} exist?")

    assert commits_since(workflow, report_commit) > 10
    assert all(REPORT_FILE not in commit.files for commit in workflow.workspace.history(limit=10))
    await workflow.approve(Phase.TESTS)
    assert workflow.status().phases[Phase.TESTS].status is Status.APPROVED


async def test_real_workflow_send_to_code_accept_approve_rerun_and_approve(
    tmp_path: Path,
) -> None:
    workflow, adapter, diagnosis_id = await failed_workflow_with_scripted_p4_fix(tmp_path)
    failed_report = workflow.workspace.read(REPORT_FILE)
    report_commit = workflow.workspace.history(REPORT_FILE, limit=1)[0].sha

    handed_off = await workflow.send_to_code(diagnosis_id)
    accepted = await workflow.accept_proposal(Phase.CODE, 0)
    await workflow.approve(Phase.CODE)
    adapter.result = report()
    adapter.calls.clear()

    assert handed_off.proposal is not None
    assert accepted.commit is not None and accepted.commit.author.name == "code-agent"
    assert commits_since(workflow, report_commit) >= 9
    rerun = await workflow.revise(Phase.TESTS, "Re-run failed tests")
    approved = await workflow.approve(Phase.TESTS)

    sequence = load_run_sequence(workflow.workspace)
    assert rerun.commit is not None and rerun.questions == []
    assert sequence.trigger == "code_fix"
    assert sequence.trigger_commit_sha == accepted.commit.sha
    assert sequence.supersedes_report_sha256 == hashlib.sha256(failed_report.encode()).hexdigest()
    assert [run.kind for run in sequence.runs] == ["selected", "full"]
    assert all(run.source_commit_sha == accepted.commit.sha for run in sequence.runs)
    assert adapter.calls[0][1] == sequence.runs[0].selected_nodeids
    assert adapter.calls[1][1] is None
    assert approved.reason.startswith("Approve tests")
    assert workflow.status().phases[Phase.TESTS].status is Status.APPROVED


async def test_tests_tab_is_current_only_when_the_approval_guard_would_accept(
    tmp_path: Path,
) -> None:
    from aise.web.testing import testing_view

    workflow, agent, _ = await drafted_workflow(tmp_path / "todo")
    assert testing_view(workflow.workspace).state == "current"
    agent.validate_approval(workflow._context(Phase.TESTS))

    path = "tests/unit/test_service.py"
    workflow.workspace.save(
        [FileChange(path=path, content=workflow.workspace.read(path) + "\n# hand edit\n")],
        DEVELOPER,
        "Developer edits a generated test",
    )

    view = testing_view(workflow.workspace)
    with pytest.raises(GateError) as refused:
        agent.validate_approval(workflow._context(Phase.TESTS))
    assert "stale" in str(refused.value)
    assert view.state == "stale"
    assert view.problem == "test evidence is stale because the test files changed"
    assert not view.can_analyze
