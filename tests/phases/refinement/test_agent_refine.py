from pathlib import Path

import pytest

from aise.core import AgentRunner, ScriptedLLM
from aise.phases.design import load_model, model_text, render
from aise.phases.design.model import DESIGN_FILE, Attribute
from aise.phases.refinement import RefiningDesignAgent
from aise.phases.refinement.agent import EditPlan
from aise.phases.refinement.edits import AddAttribute, RemoveClass, RenameClass
from aise.phases.requirements import RequirementsAgent
from aise.store import Author, FileChange
from aise.web.standin import StandInAgent
from aise.workflow import GateError, Phase, PhaseContext, Status, Workflow

from ..design.test_integration import requirements_then_design
from .conftest import AGENT, context, says, todo_model

RENAME = EditPlan(
    edits=[
        RenameClass(old="Task", new="TodoItem"),
        AddAttribute(class_name="TodoItem", attribute=Attribute(name="priority", type="int")),
    ],
    explanation="TodoItem is the word the requirements use; priority orders the list.",
)


def designed(tmp_path: Path, llm: ScriptedLLM) -> PhaseContext:
    ctx = context(tmp_path, llm)
    files = {DESIGN_FILE: model_text(todo_model()), **render(todo_model())}
    ctx.workspace.save([FileChange(path=p, content=c) for p, c in files.items()], AGENT, "design")
    return ctx


async def test_a_change_request_becomes_a_proposal_and_nothing_is_committed(
    tmp_path: Path,
) -> None:
    llm = ScriptedLLM([says(RENAME)])
    ctx = designed(tmp_path, llm)
    head = ctx.workspace.history(limit=1)[0].sha

    outcome = await RefiningDesignAgent().revise(ctx, "Call it TodoItem and add a priority")

    assert outcome.commit is None
    assert ctx.workspace.history(limit=1)[0].sha == head
    assert outcome.proposal is not None
    assert outcome.proposal.base_sha == head
    [option] = outcome.proposal.options
    assert option.explanation == RENAME.explanation
    assert "Renamed: class:Task → class:TodoItem" in option.impact_text
    assert "added attribute TodoItem.priority" in option.impact_text
    assert "design/class.mmd" in option.impact_text
    assert len(option.payload["edits"]) == 2
    assert "2 changes" in outcome.summary
    task = llm.calls[0].messages[-1].content or ""
    assert "Call it TodoItem and add a priority" in task
    assert '"TaskRepository"' in task and "REQ-1" in task and "D-1 · Task is an entity" in task


async def test_a_focused_element_is_shown_to_the_planner(tmp_path: Path) -> None:
    llm = ScriptedLLM([says(RENAME)])
    ctx = designed(tmp_path, llm)

    await RefiningDesignAgent().revise(ctx, "[focus: class:Task] Call it TodoItem")

    task = llm.calls[0].messages[-1].content or ""
    assert "The developer points at class:Task" in task
    assert "Call it TodoItem" in task and "[focus:" not in task


async def test_failed_edits_get_exactly_one_more_planner_call(tmp_path: Path) -> None:
    broken = EditPlan(edits=[RemoveClass(name="Ghost")], explanation="oops")
    llm = ScriptedLLM([says(broken), says(RENAME)])
    ctx = designed(tmp_path, llm)

    outcome = await RefiningDesignAgent().revise(ctx, "Call it TodoItem")

    assert len(llm.calls) == 2
    retry = llm.calls[1].messages[-1].content or ""
    assert "remove_class: there is no class 'Ghost'" in retry
    assert outcome.proposal is not None
    assert outcome.proposal.options[0].explanation == RENAME.explanation


async def test_new_error_findings_trigger_a_retry_and_remaining_ones_are_listed(
    tmp_path: Path,
) -> None:
    removes = EditPlan(edits=[RemoveClass(name="TaskRepository")], explanation="not needed")
    llm = ScriptedLLM([says(removes), says(removes)])
    ctx = designed(tmp_path, llm)

    outcome = await RefiningDesignAgent().revise(ctx, "Drop the repository")

    assert len(llm.calls) == 2
    assert "unknown-reference (sequence:add-task)" in (llm.calls[1].messages[-1].content or "")
    assert outcome.proposal is not None
    text = outcome.proposal.options[0].impact_text
    assert "Remaining problems" in text and "unknown-reference (sequence:add-task)" in text


async def test_nothing_applicable_means_no_proposal(tmp_path: Path) -> None:
    nothing = EditPlan(edits=[], explanation="The design already does this.")
    ctx = designed(tmp_path, ScriptedLLM([says(nothing)]))

    outcome = await RefiningDesignAgent().revise(ctx, "Make tasks completable")

    assert outcome.proposal is None and outcome.commit is None
    assert "No change" in outcome.summary and "already does this" in outcome.summary


async def test_accept_re_applies_the_edits_and_commits_once(tmp_path: Path) -> None:
    ctx = designed(tmp_path, ScriptedLLM([says(RENAME)]))
    agent = RefiningDesignAgent()
    proposal = (await agent.revise(ctx, "Call it TodoItem")).proposal
    assert proposal is not None

    outcome = await agent.accept(ctx, proposal, 0)

    assert outcome.commit is not None
    assert DESIGN_FILE in outcome.commit.files and "design/class.mmd" in outcome.commit.files
    assert "design/use-case.mmd" not in outcome.commit.files  # unchanged views stay
    saved = load_model(ctx.workspace)
    assert saved is not None
    assert saved.classes[0].name == "TodoItem"
    assert saved.version == todo_model().version + 1


async def test_accept_refuses_edits_that_no_longer_apply(tmp_path: Path) -> None:
    ctx = designed(tmp_path, ScriptedLLM([says(RENAME)]))
    agent = RefiningDesignAgent()
    proposal = (await agent.revise(ctx, "Call it TodoItem")).proposal
    assert proposal is not None
    changed = todo_model()
    changed.classes[0].name = "Todo"  # the developer renamed it meanwhile
    ctx.workspace.save([FileChange(path=DESIGN_FILE, content=model_text(changed))], AGENT, "x")

    with pytest.raises(GateError, match="no longer applies"):
        await agent.accept(ctx, proposal, 0)


async def test_through_the_workflow_accepting_makes_approved_code_stale(tmp_path: Path) -> None:
    script = requirements_then_design(RENAME)
    workflow = Workflow.create(
        tmp_path / "wf",
        name="Todo",
        description="A todo app",
        agents={
            Phase.REQUIREMENTS: RequirementsAgent(),
            Phase.DESIGN: RefiningDesignAgent(),
            Phase.CODE: StandInAgent(Phase.CODE),
        },
        runner=AgentRunner(script),
        developer=Author(kind="developer", name="Ada"),
    )
    for phase in (Phase.REQUIREMENTS, Phase.DESIGN, Phase.CODE):
        await workflow.start(phase)
        await workflow.approve(phase)

    outcome = await workflow.revise(Phase.DESIGN, "Call it TodoItem")
    assert outcome.proposal is not None
    assert "Becomes stale on accept: code" in outcome.proposal.options[0].impact_text
    assert workflow.status().phases[Phase.CODE].status is Status.APPROVED

    await workflow.accept_proposal(Phase.DESIGN, 0)

    assert workflow.status().phases[Phase.CODE].status is Status.STALE
    assert workflow.proposal(Phase.DESIGN) is None


async def test_preview_shows_current_and_accepted_text_of_each_changed_view(
    tmp_path: Path,
) -> None:
    ctx = designed(tmp_path, ScriptedLLM([says(RENAME)]))
    agent = RefiningDesignAgent()
    proposal = (await agent.revise(ctx, "Call it TodoItem")).proposal
    assert proposal is not None

    views = {
        path: (before, after) for path, before, after in agent.preview(ctx.workspace, proposal, 0)
    }

    assert sorted(views) == [
        "design/class.mmd",
        "design/component.mmd",
        "design/sequence-complete-task.mmd",
    ]
    before, after = views["design/class.mmd"]
    assert "class Task {" in before and "class TodoItem {" in after
    assert "+priority: int" in after
