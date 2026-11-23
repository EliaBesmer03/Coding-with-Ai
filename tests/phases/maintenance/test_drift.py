"""P7 drift and sync on real showcase workspaces with hand edits."""

from pathlib import Path

import pytest

from aise.adapters.python import PythonAdapter
from aise.phases.codegen import load_plan
from aise.phases.design.ids import highest_design_ids
from aise.phases.design.model import load_model
from aise.phases.maintenance.drift import code_design_drift, drift_items
from aise.phases.maintenance.sync import code_instruction, design_edits_from_code
from aise.workflow import Phase
from tests.phases.deployment.conftest import CASES, approved_workflow

EXTRA = """

    def count_open(self) -> int:
        return len(self.list_open_tasks())


class TaskStatistics:
    def __init__(self, total: int) -> None:
        self.total = total

    def ratio(self, done: int) -> float:
        return done / self.total


class StatisticsError(Exception):
    pass


class _Helper:
    pass
"""


def workspace(tmp_path: Path, case: str = "todo-cli"):  # type: ignore[no-untyped-def]
    workflow, _, _ = approved_workflow(tmp_path, case, [])
    return workflow, workflow.state.phases[Phase.CODE].approved_sha


def edit_service(workflow, old: str = "", new: str = "", append: str = "") -> None:  # type: ignore[no-untyped-def]
    path = workflow.workspace.root / "src" / "todo_cli" / "service.py"
    text = path.read_text()
    if old:
        assert old in text
        text = text.replace(old, new)
    path.write_text(text + append)


def snapshot(root: Path) -> dict[str, bytes]:
    """Every file except the gitignored trace-index cache that any trace query refreshes."""
    files = {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}
    files.pop(".aise/trace.json", None)
    return files


@pytest.mark.parametrize("case", CASES)
def test_approved_showcases_are_in_sync(tmp_path: Path, case: str) -> None:
    workflow, sha = workspace(tmp_path, case)
    report = code_design_drift(workflow.workspace, PythonAdapter(), sha)
    assert report.in_sync, report.items


def test_pre_existing_divergence_is_reported_as_accepted(tmp_path: Path) -> None:
    workflow, sha = workspace(tmp_path, "group-chat")
    with_baseline = code_design_drift(workflow.workspace, PythonAdapter(), sha)
    without = code_design_drift(workflow.workspace, PythonAdapter())
    assert with_baseline.in_sync and with_baseline.accepted
    assert {i.key() for i in with_baseline.accepted} == {i.key() for i in without.items}
    assert all(item.accepted for item in with_baseline.accepted)


def test_hand_edits_become_drift_without_side_effects(tmp_path: Path) -> None:
    workflow, sha = workspace(tmp_path)
    edit_service(
        workflow,
        "    def mark_done(self, number: int) -> None:",
        "    def mark_done(self, number: int, note: str) -> None:",
        EXTRA,
    )
    before = snapshot(workflow.workspace.root)
    report = code_design_drift(workflow.workspace, PythonAdapter(), sha)
    assert snapshot(workflow.workspace.root) == before
    found = {(i.layer, i.rule, i.subject) for i in report.items}
    assert found == {
        ("design_code", "operation-signature", "class:TaskService.mark_done"),
        ("code_design", "operation-extra", "class:TaskService.count_open"),
        ("code_design", "class-extra", "class:TaskStatistics"),
    }  # exceptions and private classes are implementation details
    assert all("design_follows_code" in i.repair for i in report.items)


def test_removed_operation_is_design_code_drift(tmp_path: Path) -> None:
    workflow, sha = workspace(tmp_path)
    edit_service(
        workflow,
        "    def delete_task(self, number: int) -> None:",
        "    def _delete_task(self, number: int) -> None:",
    )
    rules = {
        (i.rule, i.subject)
        for i in code_design_drift(workflow.workspace, PythonAdapter(), sha).items
    }
    assert ("operation-visibility", "class:TaskService.delete_task") in rules or (
        "operation-missing",
        "class:TaskService.delete_task",
    ) in rules


def test_design_follows_code_resolves_every_syncable_item(tmp_path: Path) -> None:
    workflow, sha = workspace(tmp_path)
    edit_service(
        workflow,
        "    def mark_done(self, number: int) -> None:",
        "    def mark_done(self, number: int, note: str) -> None:",
        EXTRA,
    )
    report = code_design_drift(workflow.workspace, PythonAdapter(), sha)
    design = load_model(workflow.workspace)
    files = {
        p: workflow.workspace.read(p) for p in workflow.workspace.files() if p.startswith("src/")
    }
    model = PythonAdapter().code_model(files)
    sync = design_edits_from_code(
        design, model, report.items, highest_design_ids(workflow.workspace)
    )  # type: ignore[arg-type]
    assert [edit.op for edit in sync.edits] == ["update_operation", "add_operation", "add_class"]
    assert sync.skipped == [] and sync.design is not None
    added = next(c for c in sync.design.classes if c.name == "TaskStatistics")
    assert [o.name for o in added.operations] == ["ratio"] and added.attributes[0].name == "total"
    remaining = drift_items(
        sync.design,
        load_plan(workflow.workspace),
        workflow.workspace.requirements(),
        files,
        PythonAdapter(),
    )
    assert remaining == []


def test_code_instruction_is_deterministic_and_actionable(tmp_path: Path) -> None:
    workflow, sha = workspace(tmp_path)
    edit_service(workflow, append=EXTRA)
    items = code_design_drift(workflow.workspace, PythonAdapter(), sha).items
    text = code_instruction(items)
    assert text == code_instruction(items)
    assert "count_open" in text and "TaskStatistics" in text and "remove it from the code" in text
