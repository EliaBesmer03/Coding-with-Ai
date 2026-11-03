from pathlib import Path

import pytest

from aise.core import Completion, Message, ScriptedLLM
from aise.phases.design import DesignAgent, load_model
from aise.phases.design.agent import CriticReview, UseCasesOutput
from aise.phases.design.model import (
    Decision,
    DesignModel,
    Sequence,
    Step,
    UseCase,
)

from .conftest import context, says, stage_outputs, todo_model


async def drafted(tmp_path: Path) -> None:
    llm = ScriptedLLM([says(o) for o in [*stage_outputs(todo_model()), CriticReview()]])
    await DesignAgent().draft(context(tmp_path, llm))


def with_archive() -> DesignModel:
    """todo_model plus a use case 'Archive task' (new) and a decision about it (new)."""
    model = todo_model()
    model.use_cases.append(
        UseCase(id="new-1", name="Archive task", actors=["User"], requirements=["REQ-2"])
    )
    model.classes[1].operations.append(
        model.classes[0].operations[0].model_copy(update={"name": "archive"})
    )
    model.sequences.append(
        Sequence(
            name="archive-task",
            use_case="UC-3",
            participants=["User", "TaskService"],
            steps=[Step(source="User", target="TaskService", message="archive()")],
        )
    )
    model.decisions.append(
        Decision(id="", title="Archive instead of delete", decision="Keep archived tasks")
    )
    return model


async def test_revise_keeps_ids_and_numbers_new_elements_after_them(tmp_path: Path) -> None:
    await drafted(tmp_path)
    use_cases, domain, behaviour, architecture = stage_outputs(with_archive())
    assert isinstance(use_cases, UseCasesOutput)
    use_cases.use_cases[:2] = todo_model().use_cases  # the model keeps UC-1 and UC-2
    llm = ScriptedLLM(
        [says(o) for o in [use_cases, domain, behaviour, architecture, CriticReview()]]
    )
    ctx = context(tmp_path, llm)

    outcome = await DesignAgent().revise(ctx, "Tasks can be archived")

    saved = load_model(ctx.workspace)
    assert saved is not None
    assert [u.id for u in saved.use_cases] == ["UC-1", "UC-2", "UC-3"]
    assert [d.id for d in saved.decisions] == ["D-1", "D-2"]
    assert [c.name for c in saved.classes] == ["Task", "TaskService", "TaskRepository"]
    assert saved.version == 2
    assert outcome.commit is not None
    assert outcome.summary.startswith("Revised the design: 3 use cases, 3 classes")
    first = llm.calls[0].messages[-1].content or ""
    assert "Tasks can be archived" in first
    assert "Current design (keep the names and IDs" in first and '"UC-2"' in first


async def test_revise_without_a_design_drafts_one(tmp_path: Path) -> None:
    llm = ScriptedLLM([says(o) for o in [*stage_outputs(todo_model()), CriticReview()]])
    ctx = context(tmp_path, llm)

    outcome = await DesignAgent().revise(ctx, "Keep it small")

    assert outcome.commit is not None
    assert "Keep it small" in (llm.calls[0].messages[-1].content or "")
    assert load_model(ctx.workspace) is not None


async def test_model_failures_propagate_and_nothing_is_saved(tmp_path: Path) -> None:
    await drafted(tmp_path)
    ctx = context(tmp_path, ScriptedLLM([says(stage_outputs(todo_model())[0])]))  # then exhausted
    before = ctx.workspace.history(limit=1)[0].sha

    with pytest.raises(AssertionError, match="exhausted"):
        await DesignAgent().revise(ctx, "Add tags")

    assert ctx.workspace.history(limit=1)[0].sha == before


async def test_discuss_answers_from_the_decision_log_and_changes_nothing(tmp_path: Path) -> None:
    await drafted(tmp_path)
    answer = Completion(
        message=Message(role="assistant", content="See D-1: tasks change state."),
        model="scripted",
    )
    llm = ScriptedLLM([answer])
    ctx = context(tmp_path, llm)
    before = ctx.workspace.history(limit=1)[0].sha

    reply = await DesignAgent().discuss(ctx, "Why is Task an entity?")

    assert reply == "See D-1: tasks change state."
    task = llm.calls[0].messages[-1].content or ""
    assert "Decision log:" in task
    assert "D-1 · Task is an entity" in task
    assert "Alternatives: Value object" in task
    assert "Why is Task an entity?" in task
    assert "REQ-1" in task and "TaskRepository" in task
    assert ctx.workspace.history(limit=1)[0].sha == before


async def test_discuss_without_a_design_needs_no_model_call(tmp_path: Path) -> None:
    ctx = context(tmp_path, ScriptedLLM([]))
    reply = await DesignAgent().discuss(ctx, "Why?")
    assert "no design yet" in reply
