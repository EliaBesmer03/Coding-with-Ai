from pathlib import Path

from aise.workflow import Phase, Status, Workflow, WorkflowEvent

from .conftest import DEVELOPER, FakeAgent, make_workflow


async def approve_up_to(workflow: Workflow, last: Phase) -> None:
    for phase in Phase:
        await workflow.start(phase)
        await workflow.approve(phase)
        if phase is last:
            return


async def test_revised_requirements_make_approved_design_and_code_stale(
    tmp_path: Path, agents: dict[Phase, FakeAgent]
) -> None:
    workflow = make_workflow(tmp_path, agents)
    await approve_up_to(workflow, Phase.CODE)
    events: list[WorkflowEvent] = []
    workflow.subscribe(events.append)

    outcome = await workflow.revise(Phase.REQUIREMENTS, "Tasks need a due date")

    phases = workflow.status().phases
    assert outcome.commit is not None
    assert phases[Phase.REQUIREMENTS].status is Status.IN_REVIEW
    for phase in (Phase.DESIGN, Phase.CODE):
        reason = phases[phase].stale_reason
        assert phases[phase].status is Status.STALE
        assert reason is not None
        assert (reason.phase, reason.sha, reason.files) == (
            Phase.REQUIREMENTS,
            outcome.commit.sha,
            ["requirements.md"],
        )
    assert phases[Phase.TESTS].status is Status.NOT_STARTED
    assert [e.phase for e in events if e.kind == "stale"] == [Phase.DESIGN, Phase.CODE]


async def test_re_approving_the_changed_phase_keeps_downstream_stale(
    tmp_path: Path, agents: dict[Phase, FakeAgent]
) -> None:
    workflow = make_workflow(tmp_path, agents)
    await approve_up_to(workflow, Phase.DESIGN)
    await workflow.revise(Phase.REQUIREMENTS, "Tasks need a due date")

    await workflow.approve(Phase.REQUIREMENTS)

    phases = workflow.status().phases
    assert phases[Phase.REQUIREMENTS].status is Status.APPROVED
    assert phases[Phase.DESIGN].status is Status.STALE


async def test_revising_a_stale_phase_and_approving_clears_it(
    tmp_path: Path, agents: dict[Phase, FakeAgent]
) -> None:
    workflow = make_workflow(tmp_path, agents)
    await approve_up_to(workflow, Phase.DESIGN)
    await workflow.revise(Phase.REQUIREMENTS, "Tasks need a due date")
    await workflow.approve(Phase.REQUIREMENTS)

    await workflow.revise(Phase.DESIGN, "Add dueDate to Task")
    await workflow.approve(Phase.DESIGN)

    design = workflow.status().phases[Phase.DESIGN]
    assert (design.status, design.stale_reason) == (Status.APPROVED, None)


async def test_agent_change_to_design_makes_code_stale_without_drift(
    tmp_path: Path, agents: dict[Phase, FakeAgent]
) -> None:
    workflow = make_workflow(tmp_path, agents)
    await approve_up_to(workflow, Phase.CODE)

    await workflow.revise(Phase.DESIGN, "Split TaskService")

    phases = workflow.status().phases
    assert phases[Phase.CODE].status is Status.STALE
    assert phases[Phase.REQUIREMENTS].status is Status.APPROVED
    assert all(state.drift_suspected is None for state in phases.values())


async def test_hand_edit_of_code_is_adopted_and_marks_drift(
    tmp_path: Path, agents: dict[Phase, FakeAgent]
) -> None:
    workflow = make_workflow(tmp_path, agents)
    await approve_up_to(workflow, Phase.DEPLOYMENT)
    task = workflow.workspace.root / "src/todo/task.py"
    task.write_text(task.read_text() + "    done: bool = False\n")
    events: list[WorkflowEvent] = []
    workflow.subscribe(events.append)

    adoption = await workflow.sync_hand_edits()

    phases = workflow.status().phases
    assert adoption is not None and adoption.commit is not None
    assert adoption.commit.author == DEVELOPER
    assert adoption.commit.files == ["src/todo/task.py"]
    assert phases[Phase.TESTS].status is Status.STALE
    assert phases[Phase.DEPLOYMENT].status is Status.STALE
    drift = phases[Phase.DESIGN].drift_suspected
    assert phases[Phase.DESIGN].status is Status.APPROVED
    assert drift is not None and drift.files == ["src/todo/task.py"]
    assert {e.kind for e in events} >= {"commit", "stale"}


async def test_hand_edit_of_pyproject_is_a_code_change(
    tmp_path: Path, agents: dict[Phase, FakeAgent]
) -> None:
    workflow = make_workflow(tmp_path, agents)
    await approve_up_to(workflow, Phase.DEPLOYMENT)
    (workflow.workspace.root / "pyproject.toml").write_text(
        '[project]\nname = "todo"\ndependencies = ["fastapi"]\n'
    )

    adoption = await workflow.sync_hand_edits()

    phases = workflow.status().phases
    assert adoption is not None and adoption.commit is not None
    assert adoption.commit.files == ["pyproject.toml"]
    assert phases[Phase.CODE].status is Status.APPROVED
    for phase in (Phase.TESTS, Phase.DEPLOYMENT):
        reason = phases[phase].stale_reason
        assert phases[phase].status is Status.STALE
        assert reason is not None
        assert (reason.phase, reason.files) == (Phase.CODE, ["pyproject.toml"])
    drift = phases[Phase.DESIGN].drift_suspected
    assert drift is not None
    assert (drift.phase, drift.files) == (Phase.CODE, ["pyproject.toml"])


async def test_nothing_to_adopt_changes_nothing(
    tmp_path: Path, agents: dict[Phase, FakeAgent]
) -> None:
    workflow = make_workflow(tmp_path, agents)
    await approve_up_to(workflow, Phase.REQUIREMENTS)
    commits_before = len(workflow.workspace.history())

    assert await workflow.sync_hand_edits() is None
    assert len(workflow.workspace.history()) == commits_before


async def test_stale_marks_survive_reopen(tmp_path: Path, agents: dict[Phase, FakeAgent]) -> None:
    workflow = make_workflow(tmp_path, agents)
    await approve_up_to(workflow, Phase.DESIGN)
    await workflow.revise(Phase.REQUIREMENTS, "Tasks need a due date")

    reopened = Workflow.open(workflow.workspace.root, agents=agents, runner=workflow.runner)

    assert reopened.status().phases[Phase.DESIGN].status is Status.STALE


async def test_state_without_last_seen_sha_starts_tracking_from_head(
    tmp_path: Path, agents: dict[Phase, FakeAgent]
) -> None:
    workflow = make_workflow(tmp_path, agents)
    await approve_up_to(workflow, Phase.DESIGN)
    workflow.state.last_seen_sha = None  # e.g. state written by an older version

    await workflow.start(Phase.CODE)

    assert workflow.status().phases[Phase.DESIGN].status is Status.APPROVED
    assert workflow.state.last_seen_sha is not None
