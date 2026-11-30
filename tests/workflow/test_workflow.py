import asyncio
from pathlib import Path

import pytest

from aise.core import AgentRunner, ScriptedLLM
from aise.core.errors import ModelUnavailableError
from aise.core.types import Attempt, ModelRole
from aise.workflow import (
    GateError,
    Phase,
    PhaseContext,
    PhaseFailedError,
    PhaseOutcome,
    Status,
    Workflow,
    WorkflowBusyError,
    WorkflowEvent,
)
from aise.workflow.conversation import Conversations

from .conftest import DEVELOPER, FakeAgent, fake_agents, make_workflow


class ProvenanceAgent(FakeAgent):
    """Captures the complete context exactly as the workflow supplied it."""

    def __init__(self, phase: Phase, questions: list[str] | None = None) -> None:
        super().__init__(phase, questions=questions)
        self.contexts: list[PhaseContext] = []

    async def _work(self, ctx: PhaseContext, op: str, instruction: str | None) -> PhaseOutcome:
        self.contexts.append(ctx)
        return await super()._work(ctx, op, instruction)

    async def discuss(self, ctx: PhaseContext, message: str) -> str:
        self.contexts.append(ctx)
        if self.error is not None:
            raise self.error
        return await super().discuss(ctx, message)


class ApprovalGuardAgent(FakeAgent):
    """A phase agent with the optional synchronous approval contract."""

    def __init__(self, error: Exception | None = None) -> None:
        super().__init__(Phase.REQUIREMENTS)
        self.approval_contexts: list[PhaseContext] = []
        self.approval_error = error

    def validate_approval(self, ctx: PhaseContext) -> None:
        self.approval_contexts.append(ctx)
        if self.approval_error is not None:
            raise self.approval_error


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


async def test_approval_guard_receives_a_fresh_context_and_can_permit_approval(
    tmp_path: Path,
) -> None:
    from aise.workflow import GuardsApproval

    guard = ApprovalGuardAgent()
    workflow = make_workflow(tmp_path, fake_agents(requirements=guard))
    await workflow.start(Phase.REQUIREMENTS)

    commit = await workflow.approve(Phase.REQUIREMENTS)

    assert isinstance(guard, GuardsApproval)
    assert commit.author == DEVELOPER
    assert len(guard.approval_contexts) == 1
    ctx = guard.approval_contexts[0]
    assert ctx.developer == DEVELOPER
    assert ctx.phases[Phase.REQUIREMENTS].status is Status.IN_REVIEW
    assert ctx.conversation_entries[-1].content == "draft of requirements done"


async def test_approval_guard_refusal_changes_no_state_artefact_or_commit(tmp_path: Path) -> None:
    guard = ApprovalGuardAgent(GateError("test evidence is stale"))
    workflow = make_workflow(tmp_path, fake_agents(requirements=guard))
    await workflow.start(Phase.REQUIREMENTS)
    before_state = workflow.status()
    before_head = workflow.workspace.history(limit=1)[0].sha
    before_requirements = workflow.workspace.read("requirements.md")

    with pytest.raises(GateError, match="test evidence is stale"):
        await workflow.approve(Phase.REQUIREMENTS)

    assert workflow.status() == before_state
    assert workflow.workspace.history(limit=1)[0].sha == before_head
    assert workflow.workspace.read("requirements.md") == before_requirements
    assert workflow.workspace.uncommitted_changes() == []


async def test_unexpected_approval_guard_failure_uses_phase_failure_handling(
    tmp_path: Path,
) -> None:
    guard = ApprovalGuardAgent(RuntimeError("evidence parser crashed"))
    workflow = make_workflow(tmp_path, fake_agents(requirements=guard))
    events: list[WorkflowEvent] = []
    workflow.subscribe(events.append)
    await workflow.start(Phase.REQUIREMENTS)

    with pytest.raises(PhaseFailedError, match="evidence parser crashed"):
        await workflow.approve(Phase.REQUIREMENTS)

    state = workflow.status().phases[Phase.REQUIREMENTS]
    assert state.status is Status.IN_REVIEW
    assert state.approved_sha is None
    assert state.approved_by is None
    assert state.approved_at is None
    assert state.last_error == "RuntimeError: evidence parser crashed"
    assert events[-1].kind == "error"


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


@pytest.mark.parametrize("questions", [[], ["Is there more than one user?"]])
async def test_revision_and_answer_expose_exact_current_developer_entry(
    tmp_path: Path, questions: list[str]
) -> None:
    agent = ProvenanceAgent(Phase.REQUIREMENTS, questions=questions)
    workflow = make_workflow(tmp_path, fake_agents(requirements=agent))
    await workflow.start(Phase.REQUIREMENTS)

    await workflow.revise(Phase.REQUIREMENTS, "Only one user.")

    ctx = agent.contexts[-1]
    assert [(message.role, message.content) for message in ctx.conversation] == [
        ("assistant", "draft of requirements done")
    ]
    current = ctx.conversation_entries[-1]
    assert (current.role, current.content, current.author) == (
        "user",
        "Only one user.",
        DEVELOPER.name,
    )
    assert current.at.tzinfo is not None
    assert ctx.developer == DEVELOPER

    persisted = Conversations(workflow.workspace).entries(Phase.REQUIREMENTS)
    assert persisted[-2] == current


async def test_discussion_exposes_current_entry_without_duplicating_the_prompt(
    tmp_path: Path,
) -> None:
    agent = ProvenanceAgent(Phase.REQUIREMENTS)
    workflow = make_workflow(tmp_path, fake_agents(requirements=agent))
    await workflow.start(Phase.REQUIREMENTS)

    await workflow.ask(Phase.REQUIREMENTS, "Why this requirement?")

    ctx = agent.contexts[-1]
    assert [(message.role, message.content) for message in ctx.conversation] == [
        ("assistant", "draft of requirements done")
    ]
    assert ctx.conversation_entries[-1].model_dump(exclude={"at"}) == {
        "role": "user",
        "content": "Why this requirement?",
        "author": DEVELOPER.name,
    }


async def test_failed_revision_persists_the_exact_developer_entry(tmp_path: Path) -> None:
    agent = ProvenanceAgent(Phase.REQUIREMENTS)
    workflow = make_workflow(tmp_path, fake_agents(requirements=agent))
    await workflow.start(Phase.REQUIREMENTS)
    agent.error = RuntimeError("model stopped")

    with pytest.raises(PhaseFailedError, match="model stopped"):
        await workflow.revise(Phase.REQUIREMENTS, "Keep this instruction")

    current = agent.contexts[-1].conversation_entries[-1]
    persisted = Conversations(workflow.workspace).entries(Phase.REQUIREMENTS)
    assert persisted[-1] == current


async def test_failed_discussion_persists_the_exact_developer_entry(tmp_path: Path) -> None:
    agent = ProvenanceAgent(Phase.REQUIREMENTS)
    workflow = make_workflow(tmp_path, fake_agents(requirements=agent))
    await workflow.start(Phase.REQUIREMENTS)
    agent.error = RuntimeError("model stopped")

    with pytest.raises(RuntimeError, match="model stopped"):
        await workflow.ask(Phase.REQUIREMENTS, "Keep this question")

    current = agent.contexts[-1].conversation_entries[-1]
    persisted = Conversations(workflow.workspace).entries(Phase.REQUIREMENTS)
    assert persisted[-1] == current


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


async def test_send_to_code_is_developer_only_and_hands_off_exact_p5_evidence(
    tmp_path: Path,
) -> None:
    from aise.workflow import HandsOffFixes

    class TestHandoffAgent(FakeAgent):
        phase = Phase.TESTS

        def code_fix_instruction(self, ctx: PhaseContext, diagnosis_id: str) -> str:
            return f"Fix product defect {diagnosis_id} without changing tests."

    class CodeReceiver(FakeAgent):
        phase = Phase.CODE

    code_agent = CodeReceiver(Phase.CODE)
    workflow = make_workflow(
        tmp_path,
        {
            **fake_agents(requirements=FakeAgent(Phase.REQUIREMENTS)),
            Phase.TESTS: TestHandoffAgent(Phase.TESTS),
            Phase.CODE: code_agent,
        },
    )
    for phase in (Phase.REQUIREMENTS, Phase.DESIGN, Phase.CODE):
        await workflow.start(phase)
        await workflow.approve(phase)

    outcome = await workflow.send_to_code("DIA-1")

    assert outcome.summary == "revise of code done"
    assert code_agent.calls[-1][0] == "revise"
    assert code_agent.calls[-1][2] == "Fix product defect DIA-1 without changing tests."
    assert isinstance(workflow.agents[Phase.TESTS], HandsOffFixes)
    assert not hasattr(workflow.agents[Phase.TESTS], "approve")


async def test_a_phase_interrupted_by_a_server_stop_can_continue_after_reopening(
    tmp_path: Path, agents: dict[Phase, FakeAgent]
) -> None:
    """Found in the habit-tracker walkthrough: restarting the server during P5 would leave the
    phase 'working' for ever, and nothing could start or revise it again."""
    workflow = make_workflow(tmp_path, agents)
    await workflow.start(Phase.REQUIREMENTS)
    for phase in (Phase.REQUIREMENTS, Phase.DESIGN):
        workflow.state.phases[phase].status = Status.WORKING
    workflow._persist(workflow.developer, "simulate a run that never finished")

    reopened = Workflow.open(
        workflow.workspace.root, agents=agents, runner=AgentRunner(ScriptedLLM([]))
    )
    phases = reopened.status().phases

    assert phases[Phase.REQUIREMENTS].status is Status.IN_REVIEW  # its artefacts exist
    assert phases[Phase.DESIGN].status is Status.NOT_STARTED  # nothing was saved
    assert "interrupted" in (phases[Phase.DESIGN].last_error or "")


async def test_approving_an_input_clears_the_old_error_of_a_phase_not_started_yet(
    tmp_path: Path, agents: dict[Phase, FakeAgent]
) -> None:
    """Found in the tic-tac-toe walkthrough: P4 refused the first design; after the design
    was changed and approved, the code card still showed that refusal, so it looked as if the
    new design had failed too. The error described inputs that no longer exist."""
    workflow = make_workflow(tmp_path, agents)
    await workflow.start(Phase.REQUIREMENTS)
    await workflow.approve(Phase.REQUIREMENTS)
    await workflow.start(Phase.DESIGN)
    workflow.state.phases[Phase.CODE].last_error = "GateError: design is not code-generatable"
    await workflow.approve(Phase.DESIGN)

    assert workflow.status().phases[Phase.CODE].last_error is None
