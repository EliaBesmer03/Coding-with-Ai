from pathlib import Path

import pytest

from aise.store import Author, FileChange, Workspace
from aise.workflow import (
    GateError,
    Phase,
    PhaseContext,
    PhaseOutcome,
    Status,
    Workflow,
    WorkflowError,
)
from aise.workflow.orchestrator import orchestrator_agent
from aise.workflow.proposals import (
    Proposal,
    ProposalOption,
    discard_change,
    load_proposal,
    new_proposal,
    proposal_change,
)

from .conftest import ARTEFACTS, DEVELOPER, FakeAgent, fake_agents, make_workflow

SYSTEM = Author(kind="agent", name="aise")


def workspace(tmp_path: Path) -> Workspace:
    return Workspace.create(tmp_path / "ws", name="Todo", description="todo app")


def proposal(ws: Workspace) -> Proposal:
    return new_proposal(
        ws,
        Phase.DESIGN,
        "Rename Task",
        [
            ProposalOption(
                title="Rename Task to TodoItem",
                explanation="Clearer name",
                impact_text="class:Task → class:TodoItem",
                payload={"edits": [{"op": "rename_class", "old": "Task", "new": "TodoItem"}]},
            )
        ],
    )


def test_a_proposal_round_trips_through_its_system_file(tmp_path: Path) -> None:
    ws = workspace(tmp_path)
    original = proposal(ws)

    commit = ws.save_system([proposal_change(original)], SYSTEM, "proposal")

    assert commit.files == [".aise/proposals/design.json"]
    assert load_proposal(ws, Phase.DESIGN) == original
    assert original.base_sha == ws.history(limit=2)[1].sha  # HEAD before the proposal commit
    assert len(original.id) == 12


def test_discarding_removes_the_file(tmp_path: Path) -> None:
    ws = workspace(tmp_path)
    ws.save_system([proposal_change(proposal(ws))], SYSTEM, "proposal")

    ws.save_system([discard_change(Phase.DESIGN)], SYSTEM, "discard")

    assert load_proposal(ws, Phase.DESIGN) is None


def test_no_proposal_file_means_none(tmp_path: Path) -> None:
    assert load_proposal(workspace(tmp_path), Phase.CODE) is None


class ProposingAgent(FakeAgent):
    """Design agent whose revisions are proposals; accepting writes the option's content."""

    async def revise(self, ctx: PhaseContext, instruction: str) -> PhaseOutcome:
        _, content = ARTEFACTS[self.phase]
        options = [
            ProposalOption(title=f"variant {n}", payload={"content": f"{content}%% {n}\n"})
            for n in (1, 2)
        ]
        proposal = new_proposal(ctx.workspace, self.phase, f"Proposal for: {instruction}", options)
        return PhaseOutcome(summary="Proposal ready", proposal=proposal)

    async def accept(self, ctx: PhaseContext, proposal: Proposal, option: int) -> PhaseOutcome:
        path, _ = ARTEFACTS[self.phase]
        content = str(proposal.options[option].payload["content"])
        commit = ctx.workspace.save([FileChange(path=path, content=content)], ctx.author, "accept")
        return PhaseOutcome(summary=f"Accepted {proposal.options[option].title}", commit=commit)


async def design_in_review_with_code_approved(tmp_path: Path) -> Workflow:
    workflow = make_workflow(tmp_path, fake_agents(design=ProposingAgent(Phase.DESIGN)))
    for phase in (Phase.REQUIREMENTS, Phase.DESIGN, Phase.CODE):
        await workflow.start(phase)
        await workflow.approve(phase)
    return workflow


async def test_a_proposal_is_pending_and_blocks_approval(tmp_path: Path) -> None:
    workflow = await design_in_review_with_code_approved(tmp_path)
    before = workflow.workspace.read("design/class.mmd")

    outcome = await workflow.revise(Phase.DESIGN, "rename Task")

    assert outcome.proposal is not None
    state = workflow.status().phases[Phase.DESIGN]
    assert state.proposal_id == outcome.proposal.id
    assert state.status is Status.IN_REVIEW
    assert workflow.proposal(Phase.DESIGN) == outcome.proposal
    assert workflow.workspace.read("design/class.mmd") == before
    assert workflow.status().phases[Phase.CODE].status is Status.APPROVED  # nothing changed yet
    with pytest.raises(GateError, match="proposal"):
        await workflow.approve(Phase.DESIGN)


async def test_accepting_an_option_commits_it_and_marks_later_phases_stale(
    tmp_path: Path,
) -> None:
    workflow = await design_in_review_with_code_approved(tmp_path)
    await workflow.revise(Phase.DESIGN, "rename Task")

    outcome = await workflow.accept_proposal(Phase.DESIGN, 1)

    assert outcome.commit is not None
    assert workflow.workspace.read("design/class.mmd").endswith("%% 2\n")
    assert workflow.status().phases[Phase.CODE].status is Status.STALE
    remaining = workflow.proposal(Phase.DESIGN)
    assert remaining is not None and [o.title for o in remaining.options] == ["variant 1"]
    await workflow.accept_proposal(Phase.DESIGN, 0)
    assert workflow.proposal(Phase.DESIGN) is None
    assert workflow.status().phases[Phase.DESIGN].proposal_id is None
    await workflow.approve(Phase.DESIGN)  # no longer blocked


async def test_discarding_changes_no_artefact(tmp_path: Path) -> None:
    workflow = await design_in_review_with_code_approved(tmp_path)
    await workflow.revise(Phase.DESIGN, "rename Task")
    artefacts = {p: workflow.workspace.read(p) for p in workflow.workspace.files()}

    await workflow.discard_proposal(Phase.DESIGN)

    assert {p: workflow.workspace.read(p) for p in workflow.workspace.files()} == artefacts
    assert workflow.proposal(Phase.DESIGN) is None
    assert workflow.status().phases[Phase.CODE].status is Status.APPROVED
    with pytest.raises(GateError, match="no pending proposal"):
        await workflow.discard_proposal(Phase.DESIGN)


async def test_the_pending_proposal_survives_reopening(tmp_path: Path) -> None:
    workflow = await design_in_review_with_code_approved(tmp_path)
    outcome = await workflow.revise(Phase.DESIGN, "rename Task")

    reopened = Workflow.open(workflow.workspace.root, workflow.agents, developer=DEVELOPER)

    assert reopened.status().phases[Phase.DESIGN].proposal_id == outcome.proposal.id  # type: ignore[union-attr]
    assert reopened.proposal(Phase.DESIGN) == outcome.proposal


async def test_invalid_option_or_agent_without_accept_is_refused(tmp_path: Path) -> None:
    workflow = await design_in_review_with_code_approved(tmp_path)
    await workflow.revise(Phase.DESIGN, "rename Task")
    with pytest.raises(GateError, match="option 5"):
        await workflow.accept_proposal(Phase.DESIGN, 5)

    workflow.agents[Phase.DESIGN] = FakeAgent(Phase.DESIGN)
    with pytest.raises(WorkflowError, match="cannot accept proposals"):
        await workflow.accept_proposal(Phase.DESIGN, 0)


async def test_the_orchestrator_reports_a_proposal_and_cannot_accept_it(tmp_path: Path) -> None:
    workflow = await design_in_review_with_code_approved(tmp_path)
    spec = orchestrator_agent(workflow, [])
    tools = {t.name: t for t in spec.tools}
    assert not {"accept_proposal", "discard_proposal", "approve"} & set(tools)

    change = tools["change_phase"]
    reply = await change.handler(change.args(phase=Phase.DESIGN, instruction="rename Task"))

    assert "waiting for the developer" in reply
