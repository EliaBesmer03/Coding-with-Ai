"""P7 actions in a real workflow: hand edit → drift → repair in either direction → in sync."""

from pathlib import Path

import pytest

from aise.phases.design.model import load_model
from aise.phases.maintenance import actions
from aise.phases.refinement.agent import RefiningDesignAgent
from aise.workflow import GateError, Phase, Status
from tests.phases.deployment.conftest import approved_workflow
from tests.phases.maintenance.test_drift import EXTRA

ADDED = "\n\n    def count_open(self) -> int:\n        return len(self.list_open_tasks())\n"


async def hand_edited(tmp_path: Path, append: str = ADDED):  # type: ignore[no-untyped-def]
    workflow, _, _ = approved_workflow(
        tmp_path, "todo-cli", [], agents={Phase.DESIGN: RefiningDesignAgent()}
    )
    path = workflow.workspace.root / "src" / "todo_cli" / "service.py"
    path.write_text(path.read_text() + append)
    await workflow.sync_hand_edits()
    return workflow


def status(workflow, phase: Phase) -> Status:  # type: ignore[no-untyped-def]
    return workflow.status().phases[phase].status


async def test_hand_edit_is_suspected_and_reported(tmp_path: Path) -> None:
    workflow = await hand_edited(tmp_path)
    assert workflow.status().phases[Phase.DESIGN].drift_suspected is not None
    report = actions.drift(workflow)
    assert [i.subject for i in report.items] == ["class:TaskService.count_open"]


async def test_design_follows_code_end_to_end(tmp_path: Path) -> None:
    workflow = await hand_edited(tmp_path, ADDED + EXTRA.split("\n\n    def count_open")[0])
    outcome = await actions.design_follows_code(workflow)
    proposal = workflow.proposal(Phase.DESIGN)
    assert proposal is not None and "added operation TaskService.count_open()" in outcome.summary
    current = load_model(workflow.workspace)
    assert current is not None and "count_open" not in current.model_dump_json()  # not applied yet
    before = {c.name for c in current.classes}

    await workflow.accept_proposal(Phase.DESIGN, 0)
    design = load_model(workflow.workspace)
    assert design is not None
    service = next(c for c in design.classes if c.name == "TaskService")
    assert "count_open" in [o.name for o in service.operations]
    assert {c.name for c in design.classes} == before
    assert "count_open" in workflow.workspace.read("design/class.mmd")  # the diagram is rerendered

    await workflow.approve(Phase.DESIGN)
    await workflow.approve(Phase.CODE)  # code is stale after the design change; it already matches
    report = await actions.settle(workflow)
    assert report.in_sync
    assert workflow.status().phases[Phase.DESIGN].drift_suspected is None


async def test_code_follows_design_sends_the_findings_to_the_code_agent(tmp_path: Path) -> None:
    workflow = await hand_edited(tmp_path)
    await actions.code_follows_design(workflow)
    entries = workflow.conversations.entries(Phase.CODE)
    assert "count_open" in entries[-2].content and "remove it from the code" in entries[-2].content


async def test_nothing_to_repair_is_refused(tmp_path: Path) -> None:
    workflow, _, _ = approved_workflow(
        tmp_path, "todo-cli", [], agents={Phase.DESIGN: RefiningDesignAgent()}
    )
    with pytest.raises(GateError, match="no drift"):
        await actions.design_follows_code(workflow)


async def test_second_proposal_is_refused_while_one_is_pending(tmp_path: Path) -> None:
    workflow = await hand_edited(tmp_path)
    await actions.design_follows_code(workflow)
    with pytest.raises(GateError, match="pending proposal"):
        await actions.design_follows_code(workflow)
