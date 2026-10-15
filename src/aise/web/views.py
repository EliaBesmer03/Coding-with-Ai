"""View models: what the templates need, computed from the workflow (no logic in templates)."""

from dataclasses import dataclass

from aise.web.projects import Project
from aise.workflow import Phase, PhaseState
from aise.workflow.phases import can_approve, can_revise, can_start

LABELS = {
    "not_started": "not started",
    "working": "working",
    "needs_input": "needs input",
    "in_review": "in review",
    "approved": "approved",
    "stale": "stale",
}


@dataclass
class PhaseView:
    phase: Phase
    state: PhaseState
    label: str
    can_start: bool
    can_revise: bool
    can_approve: bool
    blocked_by: str | None


def rail(project: Project) -> list[PhaseView]:
    states = project.workflow.status().phases
    busy = project.busy()
    views = []
    for phase in Phase:
        start, revise, approve = (
            can_start(states, phase),
            can_revise(states, phase),
            can_approve(states, phase),
        )
        views.append(
            PhaseView(
                phase=phase,
                state=states[phase],
                label=LABELS[states[phase].status.value],
                can_start=start is None and not busy,
                can_revise=revise is None and not busy,
                can_approve=approve is None and not busy,
                blocked_by=start if states[phase].status.value == "not_started" else None,
            )
        )
    return views
