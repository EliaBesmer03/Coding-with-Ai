import pytest

from aise.store import ArtifactKind
from aise.workflow.phases import (
    Phase,
    PhaseState,
    States,
    Status,
    after_change,
    can_approve,
    can_revise,
    can_start,
    initial_states,
    phase_of,
)


def states(**statuses: Status) -> States:
    result = initial_states()
    for name, status in statuses.items():
        result[Phase(name)] = PhaseState(status=status)
    return result


APPROVED_UP_TO_CODE = states(
    requirements=Status.APPROVED, design=Status.APPROVED, code=Status.APPROVED
)


def test_phases_are_ordered_from_requirements_to_deployment() -> None:
    assert list(Phase) == [
        Phase.REQUIREMENTS,
        Phase.DESIGN,
        Phase.CODE,
        Phase.TESTS,
        Phase.DEPLOYMENT,
    ]
    assert all(s.status is Status.NOT_STARTED for s in initial_states().values())


def test_first_phase_can_always_start() -> None:
    assert can_start(initial_states(), Phase.REQUIREMENTS) is None


def test_start_needs_the_previous_phase_approved() -> None:
    blocked = can_start(states(requirements=Status.IN_REVIEW), Phase.DESIGN)

    assert blocked is not None
    assert "requirements" in blocked
    assert can_start(states(requirements=Status.APPROVED), Phase.DESIGN) is None


def test_stale_previous_phase_blocks_with_its_own_reason() -> None:
    blocked = can_start(states(requirements=Status.STALE), Phase.DESIGN)

    assert blocked is not None
    assert "stale" in blocked


@pytest.mark.parametrize(
    "status", [Status.WORKING, Status.IN_REVIEW, Status.APPROVED, Status.STALE]
)
def test_a_phase_that_already_ran_cannot_be_started_again(status: Status) -> None:
    blocked = can_start(states(requirements=status), Phase.REQUIREMENTS)

    assert blocked is not None
    assert "revise" in blocked


@pytest.mark.parametrize(
    ("status", "allowed"),
    [
        (Status.NOT_STARTED, False),
        (Status.WORKING, False),
        (Status.NEEDS_INPUT, False),
        (Status.IN_REVIEW, True),
        (Status.APPROVED, False),
        (Status.STALE, True),  # the developer may re-approve without changes
    ],
)
def test_approve_only_from_in_review_or_stale(status: Status, allowed: bool) -> None:
    result = can_approve(states(requirements=status), Phase.REQUIREMENTS)

    assert (result is None) is allowed


def test_approve_also_needs_the_gate_open() -> None:
    blocked = can_approve(states(requirements=Status.STALE, design=Status.IN_REVIEW), Phase.DESIGN)

    assert blocked is not None
    assert "requirements" in blocked


@pytest.mark.parametrize(
    ("status", "allowed"),
    [
        (Status.NOT_STARTED, False),
        (Status.WORKING, False),
        (Status.NEEDS_INPUT, True),
        (Status.IN_REVIEW, True),
        (Status.APPROVED, True),
        (Status.STALE, True),
    ],
)
def test_revise_needs_a_phase_that_has_output(status: Status, allowed: bool) -> None:
    result = can_revise(states(requirements=status), Phase.REQUIREMENTS)

    assert (result is None) is allowed


def test_change_upstream_marks_approved_downstream_phases_stale() -> None:
    before = states(
        requirements=Status.APPROVED,
        design=Status.APPROVED,
        code=Status.APPROVED,
        tests=Status.IN_REVIEW,
    )

    after = after_change(before, Phase.REQUIREMENTS, "abc123", ["requirements.md"], by_hand=False)

    assert after[Phase.REQUIREMENTS].status is Status.APPROVED
    assert after[Phase.DESIGN].status is Status.STALE
    assert after[Phase.CODE].status is Status.STALE
    assert after[Phase.TESTS].status is Status.STALE  # drafts built on old inputs go stale too
    reason = after[Phase.CODE].stale_reason
    assert reason is not None
    assert (reason.phase, reason.sha, reason.files) == (
        Phase.REQUIREMENTS,
        "abc123",
        ["requirements.md"],
    )


@pytest.mark.parametrize("status", [Status.IN_REVIEW, Status.NEEDS_INPUT])
def test_change_upstream_marks_unapproved_downstream_drafts_stale(status: Status) -> None:
    before = states(requirements=Status.APPROVED, design=Status.APPROVED, code=status)

    after = after_change(before, Phase.DESIGN, "abc123", ["design/design.json"], by_hand=False)

    assert after[Phase.CODE].status is Status.STALE
    reason = after[Phase.CODE].stale_reason
    assert reason is not None
    assert reason.phase is Phase.DESIGN


@pytest.mark.parametrize("status", [Status.NOT_STARTED, Status.WORKING])
def test_change_upstream_leaves_phases_without_a_reviewable_draft_alone(status: Status) -> None:
    before = states(requirements=Status.APPROVED, design=Status.APPROVED, code=status)

    after = after_change(before, Phase.DESIGN, "abc123", ["design/design.json"], by_hand=False)

    assert after[Phase.CODE].status is status
    assert after[Phase.CODE].stale_reason is None


def test_after_change_does_not_mutate_its_input() -> None:
    before = states(requirements=Status.APPROVED, design=Status.APPROVED)

    after_change(before, Phase.REQUIREMENTS, "abc", ["requirements.md"], by_hand=False)

    assert before[Phase.DESIGN].status is Status.APPROVED


def test_hand_edit_of_code_sets_drift_on_design_only() -> None:
    before = states(
        requirements=Status.APPROVED,
        design=Status.APPROVED,
        code=Status.APPROVED,
        tests=Status.APPROVED,
        deployment=Status.APPROVED,
    )

    after = after_change(before, Phase.CODE, "def456", ["src/todo/service.py"], by_hand=True)

    assert after[Phase.TESTS].status is Status.STALE
    assert after[Phase.DEPLOYMENT].status is Status.STALE
    assert after[Phase.DESIGN].status is Status.APPROVED
    drift = after[Phase.DESIGN].drift_suspected
    assert drift is not None
    assert drift.files == ["src/todo/service.py"]
    assert after[Phase.REQUIREMENTS].drift_suspected is None
    assert after[Phase.CODE].drift_suspected is None


def test_agent_edits_never_set_drift() -> None:
    after = after_change(APPROVED_UP_TO_CODE, Phase.CODE, "x", ["src/a.py"], by_hand=False)

    assert after[Phase.DESIGN].drift_suspected is None


def test_hand_edit_of_requirements_sets_no_drift() -> None:
    after = after_change(
        APPROVED_UP_TO_CODE, Phase.REQUIREMENTS, "x", ["requirements.md"], by_hand=True
    )

    assert all(state.drift_suspected is None for state in after.values())
    assert after[Phase.DESIGN].status is Status.STALE


def test_unapproved_design_gets_no_drift_mark() -> None:
    before = states(requirements=Status.APPROVED, design=Status.IN_REVIEW)

    after = after_change(before, Phase.CODE, "x", ["src/a.py"], by_hand=True)

    assert after[Phase.DESIGN].drift_suspected is None


@pytest.mark.parametrize(
    ("kind", "phase"),
    [
        (ArtifactKind.REQUIREMENTS, Phase.REQUIREMENTS),
        (ArtifactKind.DIAGRAM, Phase.DESIGN),
        (ArtifactKind.CODE, Phase.CODE),
        (ArtifactKind.TEST, Phase.TESTS),
        (ArtifactKind.DEPLOYMENT, Phase.DEPLOYMENT),
        (ArtifactKind.DOC, None),
    ],
)
def test_artefact_kinds_map_to_phases(kind: ArtifactKind, phase: Phase | None) -> None:
    assert phase_of(kind) is phase
