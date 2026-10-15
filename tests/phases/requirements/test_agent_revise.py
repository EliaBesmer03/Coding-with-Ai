from pathlib import Path

import pytest

from aise.core import AgentRunner, Completion, Message, ModelRole, ScriptedLLM, ToolSpec
from aise.core.errors import ModelUnavailableError
from aise.core.types import Attempt
from aise.phases.requirements import Draft, RequirementDraft, RequirementsAgent, Review
from aise.store import Author
from aise.store.requirements import Requirement, RequirementsDoc
from aise.workflow import Phase, PhaseFailedError, Workflow

from .conftest import AGENT, DESCRIPTION, context, says


def existing(*titles: str) -> RequirementsDoc:
    return RequirementsDoc(
        project="todo",
        requirements=[
            Requirement(
                id=f"REQ-{i}",
                title=title,
                type="functional",
                priority="must",
                acceptance=[f"{title} works for a task with a title"],
            )
            for i, title in enumerate(titles, start=1)
        ],
    )


def kept(existing_id: str | None, title: str) -> RequirementDraft:
    return RequirementDraft(
        existing_id=existing_id,
        title=title,
        type="functional",
        priority="must",
        acceptance=[f"{title} is visible in the list"],
    )


async def test_revising_keeps_ids_and_numbers_new_requirements(tmp_path: Path) -> None:
    revised = Draft(
        requirements=[
            kept("REQ-1", "Add a task with a due date"),
            kept("REQ-2", "Complete a task"),
            kept(None, "Sort tasks by due date"),
        ]
    )
    llm = ScriptedLLM([says(revised), says(Review())])
    ctx = context(tmp_path, llm)
    ctx.workspace.save_requirements(existing("Add a task", "Complete a task"), AGENT, "v1")

    outcome = await RequirementsAgent().revise(ctx, "Tasks need a due date")

    doc = ctx.workspace.requirements()
    assert [(r.id, r.title) for r in doc.requirements] == [
        ("REQ-1", "Add a task with a due date"),
        ("REQ-2", "Complete a task"),
        ("REQ-3", "Sort tasks by due date"),
    ]
    writer_task = llm.calls[0].messages[-1].content or ""
    assert "REQ-2 · Complete a task" in writer_task
    assert "Tasks need a due date" in writer_task
    assert outcome.commit is not None


async def test_deleted_ids_are_not_reused_on_revision(tmp_path: Path) -> None:
    llm = ScriptedLLM(
        [says(Draft(requirements=[kept("REQ-1", "Add a task"), kept(None, "New")])), says(Review())]
    )
    ctx = context(tmp_path, llm)
    ctx.workspace.save_requirements(existing("Add a task", "Complete", "Delete"), AGENT, "v1")

    await RequirementsAgent().revise(ctx, "Drop completing and deleting, add something new")

    assert [r.id for r in ctx.workspace.requirements().requirements] == ["REQ-1", "REQ-4"]


async def test_the_instruction_counts_as_a_source(tmp_path: Path) -> None:
    with_source = kept(None, "Due dates")
    with_source.source = "tasks need a due date"
    llm = ScriptedLLM(
        [says(Draft(requirements=[kept("REQ-1", "Add a task"), with_source])), says(Review())]
    )
    ctx = context(tmp_path, llm)
    ctx.workspace.save_requirements(existing("Add a task"), AGENT, "v1")

    outcome = await RequirementsAgent().revise(ctx, "Tasks need a due date")

    assert "unknown-source" not in outcome.summary


async def test_discuss_answers_and_changes_nothing(tmp_path: Path) -> None:
    answer = Completion(
        message=Message(role="assistant", content="REQ-1 comes from 'add tasks'."), model="x"
    )
    llm = ScriptedLLM([answer])
    ctx = context(tmp_path, llm)
    ctx.workspace.save_requirements(existing("Add a task"), AGENT, "v1")
    commits = len(ctx.workspace.history())

    reply = await RequirementsAgent().discuss(ctx, "Why is REQ-1 there?")

    assert reply == "REQ-1 comes from 'add tasks'."
    assert len(ctx.workspace.history()) == commits
    task = llm.calls[0].messages[-1].content or ""
    assert "Why is REQ-1 there?" in task and "REQ-1 · Add a task" in task


class UnavailableLLM:
    async def complete(
        self, role: ModelRole, messages: list[Message], tools: list[ToolSpec] | None = None
    ) -> Completion:
        raise ModelUnavailableError(role, [Attempt(model="gemini/x", reason="quota exceeded")])


async def test_model_failures_end_up_as_last_error(tmp_path: Path) -> None:
    workflow = Workflow.create(
        tmp_path / "wf",
        name="Todo",
        description=DESCRIPTION,
        agents={Phase.REQUIREMENTS: RequirementsAgent()},
        runner=AgentRunner(UnavailableLLM()),
        developer=Author(kind="developer", name="Ada"),
    )

    with pytest.raises(PhaseFailedError):
        await workflow.start(Phase.REQUIREMENTS)

    error = workflow.status().phases[Phase.REQUIREMENTS].last_error
    assert error is not None and "ModelUnavailableError" in error and "quota exceeded" in error
