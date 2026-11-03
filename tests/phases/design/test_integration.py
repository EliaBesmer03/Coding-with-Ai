"""Approved requirements → workflow → design phase in review, reachable through the trace index."""

from pathlib import Path

from pydantic import BaseModel

from aise.core import AgentRunner, Completion, ScriptedLLM
from aise.phases.design import DesignAgent
from aise.phases.design.agent import CriticReview
from aise.phases.requirements import Analysis, Draft, RequirementDraft, RequirementsAgent, Review
from aise.store import Author
from aise.web.standin import StandInAgent
from aise.workflow import Phase, Status, Workflow

from .conftest import REQUIREMENTS, says, stage_outputs, todo_model

DRAFT = Draft(
    requirements=[
        RequirementDraft(title=r.title, type=r.type, priority=r.priority, acceptance=r.acceptance)
        for r in REQUIREMENTS.requirements
    ]
)


def requirements_then_design(*then: BaseModel | Completion) -> ScriptedLLM:
    """P1 (analyst, writer, critic) followed by P2 (four stages, critic), all clean, then
    `then` (later answers, e.g. a P3 planner's, or a plain text completion)."""
    p1 = [Analysis(), DRAFT, Review()]
    p2 = [*stage_outputs(todo_model()), CriticReview()]
    later = [o if isinstance(o, Completion) else says(o) for o in then]
    return ScriptedLLM([*(says(o) for o in [*p1, *p2]), *later])


async def test_design_phase_through_the_workflow(tmp_path: Path) -> None:
    workflow = Workflow.create(
        tmp_path / "wf",
        name="Todo",
        description="A todo app",
        agents={Phase.REQUIREMENTS: RequirementsAgent(), Phase.DESIGN: DesignAgent()},
        runner=AgentRunner(requirements_then_design()),
        developer=Author(kind="developer", name="Ada"),
    )
    await workflow.start(Phase.REQUIREMENTS)
    await workflow.approve(Phase.REQUIREMENTS)

    outcome = await workflow.start(Phase.DESIGN)

    assert workflow.status().phases[Phase.DESIGN].status is Status.IN_REVIEW
    assert outcome.commit is not None
    index = workflow.workspace.trace_index()
    assert {"use-case:UC-1", "class:Task"} <= {r.element for r in index.where("REQ-1")}
    assert "sequence-add-task:add-task" in {r.element for r in index.where("UC-1")}
    assert index.definition("UC-2") is not None
    gaps = {gap.id: gap.missing for gap in index.uncovered()}
    assert gaps["REQ-1"] == gaps["REQ-2"] == ["code", "test"]
    approved = await workflow.approve(Phase.DESIGN)
    assert approved.sha
    assert workflow.status().phases[Phase.DESIGN].status is Status.APPROVED


async def test_a_hand_edit_of_design_json_makes_later_phases_stale(tmp_path: Path) -> None:
    workflow = Workflow.create(
        tmp_path / "wf",
        name="Todo",
        description="A todo app",
        agents={
            Phase.REQUIREMENTS: RequirementsAgent(),
            Phase.DESIGN: DesignAgent(),
            Phase.CODE: StandInAgent(Phase.CODE),
        },
        runner=AgentRunner(requirements_then_design()),
        developer=Author(kind="developer", name="Ada"),
    )
    for phase in (Phase.REQUIREMENTS, Phase.DESIGN, Phase.CODE):
        await workflow.start(phase)
        await workflow.approve(phase)

    path = workflow.workspace.root / "design/design.json"
    path.write_text(path.read_text().replace('"Add task"', '"Create task"'))
    await workflow.sync_hand_edits()

    code = workflow.status().phases[Phase.CODE]
    assert code.status is Status.STALE
    assert code.stale_reason is not None
    assert code.stale_reason.phase is Phase.DESIGN
    assert code.stale_reason.files == ["design/design.json"]
