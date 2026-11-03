"""View models: what the templates need, computed from the workflow (no logic in templates)."""

from dataclasses import dataclass
from datetime import datetime

from aise.web.projects import Project
from aise.workflow import Phase, PhaseState, Reviews, WorkflowEvent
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
    has_proposal: bool = False
    can_self_review: bool = False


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
                has_proposal=states[phase].proposal_id is not None,
                can_self_review=revise is None
                and not busy
                and isinstance(project.workflow.agents.get(phase), Reviews),
            )
        )
    return views


@dataclass
class ActivityItem:
    kind: str  # css hint: phase, agent, commit, stale, error
    at: datetime
    text: str


def activity(event: WorkflowEvent) -> ActivityItem:
    """One plain-text line per event; the template escapes it."""
    payload = event.payload
    if event.kind == "phase":
        status = LABELS.get(str(payload.get("status")), str(payload.get("status")))
        text = f"{event.phase} → {status}"
    elif event.kind == "commit":
        text = f"commit {str(payload.get('sha', ''))[:7]}: {', '.join(payload.get('files', []))}"
    elif event.kind == "stale":
        if "drift" in payload:
            text = f"{event.phase}: drift suspected after hand edits"
        else:
            reason = payload.get("reason") or {}
            text = f"{event.phase} is stale ({reason.get('phase', '?')} changed)"
    elif event.kind == "error":
        text = f"error in {event.phase or 'chat'}: {payload.get('message', '')}"
    else:  # forwarded agent-core event
        inner = payload.get("payload", {})
        detail = inner.get("name") or inner.get("content") or inner.get("to_model") or ""
        text = f"{payload.get('agent', 'agent')}: {payload.get('kind', '')} {str(detail)[:160]}"
    return ActivityItem(kind=event.kind, at=event.at, text=text.strip())
