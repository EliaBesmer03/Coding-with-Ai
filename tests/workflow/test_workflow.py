import asyncio
from pathlib import Path

import pytest

from aise.core import AgentRunner, ScriptedLLM
from aise.core.errors import ModelUnavailableError
from aise.core.types import Attempt, ModelRole
from aise.workflow import (
    GateError,
    Phase,
    PhaseFailedError,
    Status,
    Workflow,
    WorkflowBusyError,
    WorkflowEvent,
)

from .conftest import DEVELOPER, FakeAgent, fake_agents, make_workflow


async def approve_up_to(workflow: Workflow, last: Phase) -> None:
    for phase in Phase:
        await workflow.start(phase)
        await workflow.approve(phase)
        if phase is last:
            return


def statuses(workflow: Workflow) -> dict[str, str]:
    return {p.value: s.status.value for p, s in workflow.status().phases.items()}


async def test_new_workflow_has_every_phase_not_started_and_survives_reopen(
    tmp_path: Path, agents: dict[Phase, FakeAgent]
) -> None:
    workflow = make_workflow(tmp_path, agents)
    await workflow.start(Phase.REQUIREMENTS)

    reopened = Workflow.open(
        workflow.workspace.root, agents=agents, runner=AgentRunner(ScriptedLLM([]))
    )

    assert statuses(make_workflow(tmp_path / "other", agents)) == {
        p.value: "not_started" for p in Phase
    }
    assert reopened.status() == workflow.status()
    assert reopened.status().phases[Phase.REQUIREMENTS].status is Status.IN_REVIEW


async def test_start_runs_the_agent_and_puts_the_phase_in_review(
    tmp_path: Path, agents: dict[Phase, FakeAgent]
) -> None:
    workflow = make_workflow(tmp_path, agents)
    events: list[WorkflowEvent] = []
    workflow.subscribe(events.append)

    outcome = await workflow.start(Phase.REQUIREMENTS)

    assert outcome.summary == "draft of requirements done"
    assert workflow.status().phases[Phase.REQUIREMENTS].status is Status.IN_REVIEW
    phase_events = [e.payload["status"] for e in events if e.kind == "phase"]
    assert phase_events == ["working", "in_review"]
    assert [e.kind for e in events].index("commit") < [e.kind for e in events].index("phase", 1)


async def test_gate_blocks_design_until_requirements_are_approved(
    tmp_path: Path, agents: dict[Phase, FakeAgent]
) -> None:
    workflow = make_workflow(tmp_path, agents)
    await workflow.start(Phase.REQUIREMENTS)

    with pytest.raises(GateError, match="requirements must be approved"):
        await workflow.start(Phase.DESIGN)

    await workflow.approve(Phase.REQUIREMENTS)
    await workflow.start(Phase.DESIGN)
    assert workflow.status().phases[Phase.DESIGN].status is Status.IN_REVIEW


async def test_approve_is_a_developer_commit_and_records_who_and_what(
    tmp_path: Path, agents: dict[Phase, FakeAgent]
) -> None:
    workflow = make_workflow(tmp_path, agents)
    await workflow.start(Phase.REQUIREMENTS)
    head_before = workflow.workspace.history(limit=1)[0].sha

    commit = await workflow.approve(Phase.REQUIREMENTS)

    state = workflow.status().phases[Phase.REQUIREMENTS]
    assert commit.author == DEVELOPER
    assert commit.reason.startswith("Approve requirements")
    assert (state.status, state.approved_sha, state.approved_by) == (
        Status.APPROVED,
        head_before,
        "Ada Lovelace",
    )
    assert state.approved_at is not None


async def test_approve_before_review_is_refused(
    tmp_path: Path, agents: dict[Phase, FakeAgent]
) -> None:
    workflow = make_workflow(tmp_path, agents)

    with pytest.raises(GateError, match="in review"):
        await workflow.approve(Phase.REQUIREMENTS)


async def test_questions_put_the_phase_in_needs_input(tmp_path: Path) -> None:
    asking = FakeAgent(Phase.REQUIREMENTS, questions=["Is there more than one user?"])
    workflow = make_workflow(tmp_path, fake_agents(requirements=asking))

    outcome = await workflow.start(Phase.REQUIREMENTS)

    state = workflow.status().phases[Phase.REQUIREMENTS]
    assert outcome.questions == ["Is there more than one user?"]
    assert state.status is Status.NEEDS_INPUT
    assert state.questions == ["Is there more than one user?"]

    await workflow.revise(Phase.REQUIREMENTS, "Only one user.")
    state = workflow.status().phases[Phase.REQUIREMENTS]
    assert (state.status, state.questions) == (Status.IN_REVIEW, [])


async def test_revising_an_approved_phase_needs_review_again(
    tmp_path: Path, agents: dict[Phase, FakeAgent]
) -> None:
    workflow = make_workflow(tmp_path, agents)
    await approve_up_to(workflow, Phase.REQUIREMENTS)

    await workflow.revise(Phase.REQUIREMENTS, "Add a due date")

    assert workflow.status().phases[Phase.REQUIREMENTS].status is Status.IN_REVIEW
    assert agents[Phase.REQUIREMENTS].calls[-1][2] == "Add a due date"


async def test_conversation_history_reaches_the_agent_next_time(
    tmp_path: Path, agents: dict[Phase, FakeAgent]
) -> None:
    workflow = make_workflow(tmp_path, agents)
    await workflow.start(Phase.REQUIREMENTS)
    await workflow.revise(Phase.REQUIREMENTS, "Add a due date")

    await workflow.revise(Phase.REQUIREMENTS, "And a priority")

    _, history, instruction = agents[Phase.REQUIREMENTS].calls[-1]
    assert instruction == "And a priority"
    assert [(m.role, m.content) for m in history] == [
        ("assistant", "draft of requirements done"),
        ("user", "Add a due date"),
        ("assistant", "revise of requirements done"),
    ]


async def test_agent_failure_restores_the_status_and_reports_the_error(tmp_path: Path) -> None:
    unavailable = ModelUnavailableError(
        ModelRole.REASONING, [Attempt(model="anthropic/x", reason="missing API key")]
    )
    failing = FakeAgent(Phase.REQUIREMENTS, error=unavailable)
    workflow = make_workflow(tmp_path, fake_agents(requirements=failing))
    events: list[WorkflowEvent] = []
    workflow.subscribe(events.append)

    with pytest.raises(PhaseFailedError, match="missing API key"):
        await workflow.start(Phase.REQUIREMENTS)

    state = workflow.status().phases[Phase.REQUIREMENTS]
    assert state.status is Status.NOT_STARTED
    assert state.last_error is not None and "ModelUnavailableError" in state.last_error
    assert events[-1].kind == "error"

    failing.error = None  # e.g. the developer added a key
    await workflow.start(Phase.REQUIREMENTS)
    state = workflow.status().phases[Phase.REQUIREMENTS]
    assert (state.status, state.last_error) == (Status.IN_REVIEW, None)


async def test_a_second_operation_while_one_runs_is_refused(tmp_path: Path) -> None:
    release = asyncio.Event()
    slow = FakeAgent(Phase.REQUIREMENTS, gate=release)
    workflow = make_workflow(tmp_path, fake_agents(requirements=slow))

    running = asyncio.create_task(workflow.start(Phase.REQUIREMENTS))
    await asyncio.sleep(0.05)
    with pytest.raises(WorkflowBusyError):
        await workflow.approve(Phase.REQUIREMENTS)
    assert workflow.status().busy

    release.set()
    await running
    assert not workflow.status().busy


async def test_unsubscribe_stops_events(tmp_path: Path, agents: dict[Phase, FakeAgent]) -> None:
    workflow = make_workflow(tmp_path, agents)
    events: list[WorkflowEvent] = []
    unsubscribe = workflow.subscribe(events.append)

    unsubscribe()
    await workflow.start(Phase.REQUIREMENTS)

    assert events == []


async def test_status_changes_are_committed_by_the_system_author(
    tmp_path: Path, agents: dict[Phase, FakeAgent]
) -> None:
    workflow = make_workflow(tmp_path, agents)

    await workflow.start(Phase.REQUIREMENTS)

    reasons = [(c.author.name, c.reason) for c in workflow.workspace.history(limit=3)]
    assert reasons == [
        ("aise", "requirements -> in_review"),
        ("requirements-agent", "draft requirements"),
        ("aise", "requirements -> working"),
    ]
