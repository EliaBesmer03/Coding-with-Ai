"""Read-only P7 view for the web shell (Maintenance tab); templates contain no logic."""

from dataclasses import dataclass, field

from aise.phases.maintenance import (
    Change,
    ChangeReport,
    CodeDrift,
    DriftItem,
    drift,
    load_changes,
    open_change,
    report,
)
from aise.web.nextstep import change_progress
from aise.workflow import GateError, Phase, Workflow


@dataclass
class MaintenanceView:
    drift: CodeDrift | None = None
    problem: str | None = None
    syncable: list[DriftItem] = field(default_factory=list)
    code_only: list[DriftItem] = field(default_factory=list)
    change: Change | None = None
    steps: list[tuple[str, str, str]] = field(default_factory=list)  # phase, purpose, state
    history: list[ChangeReport] = field(default_factory=list)
    note: str | None = None
    busy: bool = False
    can_sync_design: bool = False
    can_sync_code: bool = False
    can_start: bool = False


def maintenance_view(workflow: Workflow, *, busy: bool, note: str | None) -> MaintenanceView:
    view = MaintenanceView(note=note, busy=busy)
    try:
        view.drift = drift(workflow)
    except (GateError, ValueError) as exc:
        view.problem = f"Drift check unavailable: {exc}"
    if view.drift is not None:
        view.syncable = [i for i in view.drift.items if "design_follows_code" in i.repair]
        view.code_only = [i for i in view.drift.items if "design_follows_code" not in i.repair]
    states = workflow.status().phases
    no_pending = all(state.proposal_id is None for state in states.values())
    view.can_sync_design = (
        not busy
        and no_pending
        and bool(view.syncable)
        and states[Phase.DESIGN].status.value in ("approved", "in_review", "stale")
    )
    view.can_sync_code = not busy and no_pending and bool(view.drift and view.drift.items)
    view.change = open_change(workflow.workspace)
    view.can_start = not busy and view.change is None
    progress = change_progress(workflow)
    if progress is not None:
        view.steps = progress.steps
    for change in reversed(load_changes(workflow.workspace)):
        if change.status == "done" and len(view.history) < 5:
            view.history.append(report(workflow, change.id))
    return view
