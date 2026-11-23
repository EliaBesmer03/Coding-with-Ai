"""Phase order, statuses and the rules between them, as pure functions (see SPEC-workflow.md).

Gates: a phase starts or is approved only when its predecessor is approved. A change to
artefacts of phase k marks every approved phase after k as stale; a hand edit to code, tests
or deployment additionally marks an approved design as `drift_suspected`.
"""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel

from aise.store import ArtifactKind


class Phase(StrEnum):
    REQUIREMENTS = "requirements"
    DESIGN = "design"
    CODE = "code"
    TESTS = "tests"
    DEPLOYMENT = "deployment"


class Status(StrEnum):
    NOT_STARTED = "not_started"
    WORKING = "working"
    NEEDS_INPUT = "needs_input"
    IN_REVIEW = "in_review"
    APPROVED = "approved"
    STALE = "stale"


class ChangeReason(BaseModel):
    """Which change made a phase stale or its design suspicious."""

    phase: Phase
    sha: str
    files: list[str]


class PhaseState(BaseModel):
    status: Status = Status.NOT_STARTED
    approved_sha: str | None = None
    approved_by: str | None = None
    approved_at: datetime | None = None
    stale_reason: ChangeReason | None = None
    drift_suspected: ChangeReason | None = None
    last_error: str | None = None
    questions: list[str] = []
    proposal_id: str | None = None  # a proposal waits for the developer's accept/discard


States = dict[Phase, PhaseState]

_PHASE_OF_KIND = {
    ArtifactKind.REQUIREMENTS: Phase.REQUIREMENTS,
    ArtifactKind.DIAGRAM: Phase.DESIGN,
    ArtifactKind.CODE: Phase.CODE,
    ArtifactKind.TEST: Phase.TESTS,
    ArtifactKind.DEPLOYMENT: Phase.DEPLOYMENT,
}
_HAS_OUTPUT = {Status.NEEDS_INPUT, Status.IN_REVIEW, Status.APPROVED, Status.STALE}
_DRIFT_SOURCES = {Phase.CODE, Phase.TESTS, Phase.DEPLOYMENT}
# Any reviewable output was built from the old upstream artefacts, so a draft still in review
# (or waiting for an answer) must not stay approvable as if nothing had changed.
_STALE_ON_UPSTREAM_CHANGE = {Status.NEEDS_INPUT, Status.IN_REVIEW, Status.APPROVED}


def initial_states() -> States:
    return {phase: PhaseState() for phase in Phase}


def previous(phase: Phase) -> Phase | None:
    order = list(Phase)
    index = order.index(phase)
    return order[index - 1] if index else None


def phase_of(kind: ArtifactKind) -> Phase | None:
    return _PHASE_OF_KIND.get(kind)


def gate(states: States, phase: Phase) -> str | None:
    """Why `phase` may not proceed because of its predecessor, or None if the gate is open."""
    before = previous(phase)
    if before is None:
        return None
    status = states[before].status
    if status is Status.APPROVED:
        return None
    if status is Status.STALE:
        return f"{before} is stale after an upstream change; revise or re-approve it first"
    return f"{before} must be approved first (it is {status})"


def can_start(states: States, phase: Phase) -> str | None:
    status = states[phase].status
    if status is not Status.NOT_STARTED:
        return f"{phase} has already started ({status}); revise it instead"
    return gate(states, phase)


def can_revise(states: States, phase: Phase) -> str | None:
    status = states[phase].status
    if status not in _HAS_OUTPUT:
        return f"{phase} has nothing to revise yet ({status})"
    return gate(states, phase)


def can_approve(states: States, phase: Phase) -> str | None:
    if states[phase].proposal_id is not None:
        return f"{phase} has a pending proposal; accept or discard it first"
    status = states[phase].status
    if status not in (Status.IN_REVIEW, Status.STALE):
        return f"{phase} can only be approved when it is in review (it is {status})"
    return gate(states, phase)


def after_change(
    states: States, changed: Phase, sha: str, files: list[str], by_hand: bool
) -> States:
    """New states after a commit that changed artefacts of `changed`."""
    reason = ChangeReason(phase=changed, sha=sha, files=files)
    order = list(Phase)
    result = {phase: state.model_copy(deep=True) for phase, state in states.items()}
    for phase in order[order.index(changed) + 1 :]:
        if result[phase].status in _STALE_ON_UPSTREAM_CHANGE:
            result[phase].status = Status.STALE
            result[phase].stale_reason = reason
    design = result[Phase.DESIGN]
    if by_hand and changed in _DRIFT_SOURCES and design.status is Status.APPROVED:
        design.drift_suspected = reason
    return result
