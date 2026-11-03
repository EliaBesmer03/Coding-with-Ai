from pathlib import Path

import pytest

from aise.core import AgentRunner, ScriptedLLM
from aise.phases.design import load_model
from aise.phases.design.model import Attribute, Operation
from aise.phases.refinement import RefiningDesignAgent
from aise.phases.refinement.agent import Suggestion, Suggestions
from aise.phases.refinement.edits import AddAttribute, AddOperation, RemoveClass
from aise.phases.requirements import RequirementsAgent
from aise.store import Author
from aise.workflow import Phase, PhaseFailedError, Workflow

from ..design.test_integration import requirements_then_design
from .conftest import says
from .test_agent_refine import designed

PRIORITY = Suggestion(
    title="Give tasks a priority",
    rationale="REQ-1 lists tasks; a priority lets the list put urgent ones first.",
    finding="missing ordering",
    edits=[AddAttribute(class_name="Task", attribute=Attribute(name="priority", type="int"))],
)
REOPEN = Suggestion(
    title="Allow reopening",
    rationale="Completing by mistake cannot be undone.",
    edits=[AddOperation(class_name="Task", operation=Operation(name="reopen"))],
)
BROKEN = Suggestion(title="Drop Ghost", rationale="x", edits=[RemoveClass(name="Ghost")])
DANGLING = Suggestion(
    title="Drop the repository", rationale="y", edits=[RemoveClass(name="TaskRepository")]
)


async def test_review_turns_valid_suggestions_into_options_and_drops_invalid_ones(
    tmp_path: Path,
) -> None:
    llm = ScriptedLLM([says(Suggestions(suggestions=[PRIORITY, BROKEN, REOPEN, DANGLING]))])
    ctx = designed(tmp_path, llm)
    head = ctx.workspace.history(limit=1)[0].sha

    outcome = await RefiningDesignAgent().review(ctx)

    assert outcome.commit is None and ctx.workspace.history(limit=1)[0].sha == head
    assert outcome.proposal is not None
    options = outcome.proposal.options
    assert [o.title for o in options] == ["Give tasks a priority", "Allow reopening"]
    assert "missing ordering" in options[0].explanation and "REQ-1 lists" in options[0].explanation
    assert "added attribute Task.priority" in options[0].impact_text
    assert "Dropped 2 suggestions" in outcome.summary
    assert "Drop Ghost" in outcome.summary and "Drop the repository" in outcome.summary
    task = llm.calls[0].messages[-1].content or ""
    assert "Current design" in task and "Decision log" in task


async def test_at_most_five_suggestions_are_kept(tmp_path: Path) -> None:
    many = [
        Suggestion(
            title=f"Attribute {n}",
            rationale="r",
            edits=[AddAttribute(class_name="Task", attribute=Attribute(name=f"a{n}", type="int"))],
        )
        for n in range(7)
    ]
    ctx = designed(tmp_path, ScriptedLLM([says(Suggestions(suggestions=many))]))

    outcome = await RefiningDesignAgent().review(ctx)

    assert outcome.proposal is not None and len(outcome.proposal.options) == 5


async def test_a_review_without_suggestions_creates_no_proposal(tmp_path: Path) -> None:
    ctx = designed(tmp_path, ScriptedLLM([says(Suggestions())]))

    outcome = await RefiningDesignAgent().review(ctx)

    assert outcome.proposal is None
    assert "no improvements" in outcome.summary.lower()


async def test_suggestions_can_be_accepted_one_after_another(tmp_path: Path) -> None:
    clash = Suggestion(
        title="Priority as text",
        rationale="z",
        edits=[AddAttribute(class_name="Task", attribute=Attribute(name="priority", type="str"))],
    )
    script = requirements_then_design(Suggestions(suggestions=[PRIORITY, REOPEN, clash]))
    workflow = Workflow.create(
        tmp_path / "wf",
        name="Todo",
        description="A todo app",
        agents={Phase.REQUIREMENTS: RequirementsAgent(), Phase.DESIGN: RefiningDesignAgent()},
        runner=AgentRunner(script),
        developer=Author(kind="developer", name="Ada"),
    )
    await workflow.start(Phase.REQUIREMENTS)
    await workflow.approve(Phase.REQUIREMENTS)
    await workflow.start(Phase.DESIGN)

    outcome = await workflow.review(Phase.DESIGN)
    assert outcome.proposal is not None and len(outcome.proposal.options) == 3

    await workflow.accept_proposal(Phase.DESIGN, 0)  # priority
    await workflow.accept_proposal(Phase.DESIGN, 0)  # reopen, now first
    with pytest.raises(PhaseFailedError, match="no longer applies"):
        await workflow.accept_proposal(Phase.DESIGN, 0)  # priority exists already

    saved = load_model(workflow.workspace)
    assert saved is not None
    task = saved.classes[0]
    assert task.attributes[-1].name == "priority" and task.attributes[-1].type == "int"
    assert [o.name for o in task.operations] == ["complete", "reopen"]
    remaining = workflow.proposal(Phase.DESIGN)
    assert remaining is not None and [o.title for o in remaining.options] == ["Priority as text"]
