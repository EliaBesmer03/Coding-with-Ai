from pathlib import Path

import pytest

from aise.store import FileChange
from aise.store.errors import UnsafePathError
from aise.workflow import Phase, Status, Workflow, WorkflowEvent

from .conftest import DEVELOPER, FakeAgent, make_workflow


async def approve_up_to(workflow: Workflow, last: Phase) -> None:
    for phase in Phase:
        await workflow.start(phase)
        await workflow.approve(phase)
        if phase is last:
            return


async def test_editing_requirements_makes_approved_design_stale(
    tmp_path: Path, agents: dict[Phase, FakeAgent]
) -> None:
    workflow = make_workflow(tmp_path, agents)
    await approve_up_to(workflow, Phase.DESIGN)
    text = workflow.workspace.read("requirements.md") + "\n**Acceptance**\n- Title is trimmed\n"

    commit = await workflow.save_edit([FileChange(path="requirements.md", content=text)])

    assert commit.author == DEVELOPER
    assert commit.files == ["requirements.md"]
    design = workflow.status().phases[Phase.DESIGN]
    assert design.status is Status.STALE
    assert design.stale_reason is not None and design.stale_reason.sha == commit.sha


async def test_editing_code_marks_design_drift(
    tmp_path: Path, agents: dict[Phase, FakeAgent]
) -> None:
    workflow = make_workflow(tmp_path, agents)
    await approve_up_to(workflow, Phase.CODE)
    events: list[WorkflowEvent] = []
    workflow.subscribe(events.append)

    await workflow.save_edit(
        [FileChange(path="src/todo/task.py", content="class Task:\n    title: str\n")]
    )

    assert workflow.status().phases[Phase.DESIGN].drift_suspected is not None
    assert {"commit", "stale"} <= {e.kind for e in events}
    assert workflow.workspace.uncommitted_changes() == []


async def test_unsafe_paths_are_rejected_and_nothing_is_committed(
    tmp_path: Path, agents: dict[Phase, FakeAgent]
) -> None:
    workflow = make_workflow(tmp_path, agents)
    commits_before = len(workflow.workspace.history())

    with pytest.raises(UnsafePathError):
        await workflow.save_edit([FileChange(path=".aise/workflow.json", content="{}")])

    assert len(workflow.workspace.history()) == commits_before
    assert not workflow.status().busy
