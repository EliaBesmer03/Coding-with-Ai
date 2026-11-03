from pathlib import Path

from pydantic import BaseModel

from aise.core import ScriptedLLM
from aise.phases.design import DesignAgent, load_model, render
from aise.phases.design.agent import AddedOperation, BehaviourOutput, CriticReview
from aise.phases.design.model import DESIGN_FILE, Operation
from aise.store import FileChange

from .conftest import AGENT, context, says, stage_outputs, todo_model


def scripted(*outputs: BaseModel) -> ScriptedLLM:
    """The stage outputs plus a critic without findings."""
    return ScriptedLLM([says(o) for o in [*outputs, CriticReview()]])


async def test_draft_saves_model_and_every_view_in_one_commit(tmp_path: Path) -> None:
    llm = scripted(*stage_outputs(todo_model()))
    ctx = context(tmp_path, llm)

    outcome = await DesignAgent().draft(ctx)

    assert outcome.commit is not None
    views = render(todo_model())
    assert sorted(outcome.commit.files) == sorted([DESIGN_FILE, *views])
    assert ctx.workspace.history(limit=1)[0].sha == outcome.commit.sha
    saved = load_model(ctx.workspace)
    assert saved is not None
    assert saved.model_copy(update={"version": 0}) == todo_model()
    assert saved.version == 1
    for path, text in views.items():
        assert ctx.workspace.read(path) == text
    assert outcome.summary.startswith(
        "Designed 2 use cases, 3 classes, 2 sequences, 2 components and 1 decision."
    )


async def test_use_case_ids_are_assigned_by_code_before_the_later_stages(tmp_path: Path) -> None:
    llm = scripted(*stage_outputs(todo_model()))
    ctx = context(tmp_path, llm)

    await DesignAgent().draft(ctx)

    saved = load_model(ctx.workspace)
    assert saved is not None
    assert [(u.id, u.requirements) for u in saved.use_cases] == [
        ("UC-1", ["REQ-1"]),
        ("UC-2", ["REQ-2"]),
    ]
    domain_task = llm.calls[1].messages[-1].content or ""
    assert '"UC-1"' in domain_task and "new-0" not in domain_task


async def test_each_stage_gets_the_requirements_and_the_earlier_stages(tmp_path: Path) -> None:
    llm = scripted(*stage_outputs(todo_model()))
    ctx = context(tmp_path, llm)

    await DesignAgent().draft(ctx)

    tasks = [call.messages[-1].content or "" for call in llm.calls[:4]]
    for task in tasks:
        assert "REQ-1" in task and "Complete a task" in task
    assert "Add task" in tasks[1]  # use cases → domain
    assert "TaskRepository" in tasks[2] and "Add task" in tasks[2]  # → behaviour
    assert "add-task" in tasks[3] and "TaskService" in tasks[3]  # → architecture
    assert "TaskRepository" not in tasks[1]


async def test_operations_the_behaviour_stage_needs_are_added_to_their_classes(
    tmp_path: Path,
) -> None:
    outputs = stage_outputs(todo_model())
    behaviour = outputs[2]
    assert isinstance(behaviour, BehaviourOutput)
    behaviour.operations = [
        AddedOperation(class_name="Task", operation=Operation(name="rename")),
        AddedOperation(class_name="Task", operation=Operation(name="complete")),  # exists
        AddedOperation(class_name="Ghost", operation=Operation(name="boo")),  # unknown class
    ]
    ctx = context(tmp_path, scripted(*outputs))

    await DesignAgent().draft(ctx)

    saved = load_model(ctx.workspace)
    assert saved is not None
    task = next(c for c in saved.classes if c.name == "Task")
    assert [op.name for op in task.operations] == ["complete", "rename"]
    assert [c.name for c in saved.classes] == ["Task", "TaskService", "TaskRepository"]


async def test_stale_generated_views_are_removed_hand_made_ones_kept(tmp_path: Path) -> None:
    ctx = context(tmp_path, scripted(*stage_outputs(todo_model())))
    old = render(todo_model())["design/sequence-add-task.mmd"]
    ctx.workspace.save(
        [
            FileChange(path="design/sequence-old.mmd", content=old),
            FileChange(path="design/notes.mmd", content="flowchart LR\n  a --> b\n"),
        ],
        AGENT,
        "earlier",
    )

    outcome = await DesignAgent().draft(ctx)

    assert outcome.commit is not None
    assert "design/sequence-old.mmd" in outcome.commit.files
    assert not (ctx.workspace.root / "design/sequence-old.mmd").exists()
    assert (ctx.workspace.root / "design/notes.mmd").exists()
