"""The rules behind the "Next step" card, one row per situation."""

from dataclasses import replace

import pytest

from aise.web.explain import explain
from aise.web.nextstep import NextStep, StepInput, decide
from aise.workflow import Phase, PhaseState, Status
from aise.workflow.phases import ChangeReason


def given(
    status: Status = Status.IN_REVIEW, phase: Phase = Phase.DESIGN, **extra: object
) -> StepInput:
    state = PhaseState(status=status)
    for key in ("questions", "proposal_id", "last_error", "stale_reason"):
        if key in extra:
            setattr(state, key, extra.pop(key))
    base = StepInput(
        slug="todo",
        phase=phase,
        state=state,
        busy=False,
        working_phase=None,
        start_refused=None,
        revise_refused=None,
        approve_refused=None,
        next_phase=Phase.CODE,
        next_startable=False,
    )
    return replace(base, **extra)  # type: ignore[arg-type]


def action(step: NextStep) -> tuple[str, str] | None:
    return (step.action.kind, step.action.target) if step.action else None


@pytest.mark.parametrize(
    ("situation", "tone", "expected"),
    [
        (given(Status.WORKING, busy=True), "working", None),
        (given(Status.NOT_STARTED), "idle", ("post", "/p/todo/phases/design/start")),
        (given(Status.NOT_STARTED, start_refused="requirements must be approved"), "blocked", None),
        (given(Status.NEEDS_INPUT, questions=["Who uses it?"]), "input", ("compose", "answer")),
        (given(proposal_id="P-1"), "review", ("link", "#proposal-design")),
        (given(), "review", ("post", "/p/todo/phases/design/approve")),
        (given(Status.APPROVED, next_startable=True), "done", ("link", "/p/todo?phase=code")),
        (given(Status.APPROVED), "done", None),
        (
            given(
                Status.STALE,
                stale_reason=ChangeReason(
                    phase=Phase.REQUIREMENTS, sha="a", files=["requirements.md"]
                ),
            ),
            "stale",
            ("post", "/p/todo/phases/design/update"),
        ),
        (
            given(Status.IN_REVIEW, Phase.TESTS, failing_tests=3),
            "error",
            ("compose", "change"),
        ),
    ],
)
def test_one_card_per_situation(
    situation: StepInput, tone: str, expected: tuple[str, str] | None
) -> None:
    step = decide(situation)

    assert step.tone == tone
    assert action(step) == expected


def test_another_phase_running_points_there() -> None:
    step = decide(given(Status.IN_REVIEW, busy=True, working_phase=Phase.TESTS))

    assert step.tone == "working"
    assert action(step) == ("link", "/p/todo?phase=tests")


def test_a_retryable_failure_offers_try_again_with_the_raw_message() -> None:
    message = "ModelUnavailableError: no model available for role 'coding'"

    step = decide(given(last_error=message))

    assert step.tone == "error"
    assert "did not answer" in step.title
    assert step.raw == message
    assert action(step) == ("post", "/p/todo/phases/design/retry")


def test_a_refused_check_is_explained_with_a_quiet_retry() -> None:
    step = decide(given(last_error="GateError: selected test revision run did not pass (failed)"))

    assert "failed when aise ran it" in step.title
    assert step.action is None
    assert [(a.label, a.style) for a in step.secondary] == [("Try again", "secondary")]


def test_review_never_offers_approve_when_the_gate_refuses() -> None:
    step = decide(given(approve_refused="requirements must be approved"))

    assert step.action is None


def test_failing_tests_are_counted_in_words() -> None:
    assert decide(given(phase=Phase.TESTS, failing_tests=1)).title == "1 test fails"
    assert decide(given(phase=Phase.TESTS, failing_tests=2)).title == "2 tests fail"


@pytest.mark.parametrize(
    ("message", "retry"),
    [
        ("ModelUnavailableError: x", True),
        ("StructuredOutputError: agent did not return valid structured output", True),
        ("design has a pending proposal; accept or discard it first", False),
        ("design must be approved", False),
        ("something odd", True),
    ],
)
def test_explanations(message: str, retry: bool) -> None:
    assert explain(message).retry is retry


def test_a_proposal_that_fails_its_precheck_is_discarded_first() -> None:
    step = decide(given(proposal_id="P-1", proposal_fails=True))

    assert step.tone == "error"
    assert action(step) == ("post", "/p/todo/phases/design/proposal/discard")


def test_agent_markdown_is_rendered_but_never_html() -> None:
    from aise.web.app import inline_markdown

    html = str(inline_markdown("**tests agent** ran `pytest` <script>x</script>"))

    assert "<strong>tests agent</strong>" in html and "<code>pytest</code>" in html
    assert "<script>" not in html and "&lt;script&gt;" in html


def test_problems_the_phase_found_itself_block_approval_with_a_one_click_fix() -> None:
    step = decide(given(problems=("component-cycle (component:Core): Core -> Store -> Core",)))

    assert step.tone == "error"
    assert "must be fixed before approval" in step.title
    assert action(step) == ("post", "/p/todo/phases/design/fix")


def test_a_failed_generation_can_always_be_tried_again() -> None:
    """Found in the habit-tracker walkthrough: P4 stopped on a plan check before writing
    anything, and the card offered no way to run it again."""
    failed = "GateError: code plan remains invalid after one correction: class-resource"

    step = decide(given(Status.NOT_STARTED, Phase.CODE, last_error=failed))

    assert action(step) == ("post", "/p/todo/phases/code/retry")


def test_check_failures_posing_as_questions_offer_try_again() -> None:
    question = (
        "module-side-effect (tests/x.py): test module computes a value at import time. It "
        "remained after the one permitted test-only repair; resolve it before the suite can run."
    )

    step = decide(given(Status.NEEDS_INPUT, Phase.TESTS, questions=[question]))

    assert step.tone == "error" and "not a question" in (step.detail or "")
    assert action(step) == ("post", "/p/todo/phases/tests/retry")


def test_failing_tests_win_over_the_generic_review_question() -> None:
    """Found in the habit-tracker walkthrough: with 11 red tests the card said 'aise needs 1
    answer' for P5's 'Review the persisted run evidence' instead of naming the failures."""
    question = "Review the persisted run evidence before deciding the next correction."

    step = decide(given(Status.NEEDS_INPUT, Phase.TESTS, questions=[question], failing_tests=11))

    assert step.title == "11 tests fail"


def test_a_diagnosed_test_defect_is_fixed_in_one_click() -> None:
    """Found in the habit-tracker walkthrough: the diagnosis already said which test helper
    was wrong and how to correct it, yet the card asked the developer to type the correction."""
    step = decide(given(phase=Phase.TESTS, failing_tests=10, test_fix=True))

    assert action(step) == ("post", "/p/todo/phases/tests/fix-tests")
    assert step.action is not None and step.action.label == "Let aise fix the tests"
    assert ("compose", "change") in [(a.kind, a.target) for a in step.secondary]


def test_without_a_test_defect_the_correction_is_described_by_hand() -> None:
    step = decide(given(phase=Phase.TESTS, failing_tests=10))

    assert action(step) == ("compose", "change")


def test_an_approved_design_that_cannot_become_code_offers_the_fix() -> None:
    """Found in the tic-tac-toe walkthrough: the approved design was refused at the start of
    P4; the design card said everything was fine, so there was nothing to click."""
    problem = "external-boundary (component:A): A depends on the external B ..."
    step = decide(given(Status.APPROVED, Phase.DESIGN, problems=(problem,)))

    assert step.tone == "error"
    assert "before the code can be generated" in step.title
    assert action(step) == ("post", "/p/todo/phases/design/fix")


def test_code_refused_for_its_design_points_to_the_design() -> None:
    message = (
        "GateError: approved design is not code-generatable: external-boundary "
        "(component:A): component A needs a local interface for B"
    )
    step = decide(given(Status.NOT_STARTED, Phase.CODE, last_error=message))

    assert explain(message).retry is False
    assert "design" in step.title.lower()
    assert action(step) == ("link", "/p/todo?phase=design")


def test_a_refused_accept_points_back_to_the_waiting_proposal() -> None:
    """Found in the tic-tac-toe walkthrough: after a refused Accept the card offered 'Try
    again', which replayed 'Accept proposal: ...' as a new change request; the test agent
    wrote a different, weaker revision. The proposal itself was still waiting."""
    step = decide(
        given(
            Status.IN_REVIEW,
            Phase.TESTS,
            proposal_id="p1",
            last_error="_RevisionRunFailed: full test revision run did not pass (failed)",
        )
    )

    assert action(step) == ("link", "#proposal-tests")
    assert all(item.target != "/p/todo/phases/tests/retry" for item in step.secondary)
    assert step.raw is not None and "did not pass" in step.raw


def test_deployment_check_failures_are_not_questions_but_one_regeneration() -> None:
    """Found in the tic-tac-toe walkthrough: after the port changed, Verify checked yesterday's
    files and the card said 'aise needs 5 answers' for five check failures whose single fix is
    to regenerate the deployment from the current approved inputs."""
    questions = [
        "Fix port-mismatch (node:AppContainer): service app-container uses port 8000, the "
        "runtime contract says 8001 (Request change, or edit and Verify).",
        "Fix stale-inputs: the plan was made for other requirements/design/code than the current "
        "approved ones; regenerate the deployment (Request change, or edit and Verify).",
    ]
    step = decide(given(Status.NEEDS_INPUT, Phase.DEPLOYMENT, questions=questions))

    assert "answer" not in step.title.lower()
    assert action(step) == ("post", "/p/todo/phases/deployment/update")
    assert len(step.items) == 2


def test_a_deployment_question_also_offers_regeneration() -> None:
    step = decide(given(Status.NEEDS_INPUT, Phase.DEPLOYMENT, questions=["Mount a volume?"]))

    assert action(step) == ("compose", "answer")
    assert [(a.kind, a.target) for a in step.secondary] == [
        ("post", "/p/todo/phases/deployment/update")
    ]


def test_a_refused_proposal_that_fails_its_own_pre_check_is_discarded_not_accepted_again() -> None:
    """Found in the end-to-end run: the card offered Accept on a proposal whose pre-check had
    failed, Accept was refused, and the card offered Accept again."""
    step = decide(
        given(
            Status.IN_REVIEW,
            Phase.TESTS,
            proposal_id="p1",
            proposal_fails=True,
            last_error="_RevisionRunFailed: selected test revision run did not pass (failed)",
        )
    )

    assert action(step) == ("post", "/p/todo/phases/tests/proposal/discard")


def test_failures_recorded_before_a_code_fix_lead_to_a_rerun_first() -> None:
    """Found in the end-to-end run: after Send to code and an approved fix, the card still
    showed the old failures and their diagnoses, and the same diagnosis was sent to code again.
    When the code changed since the run, the first step is to run the failing tests again."""
    step = decide(given(Status.IN_REVIEW, Phase.TESTS, failing_tests=7, tests_outdated=True))

    assert action(step) == ("post", "/p/todo/phases/tests/tests/rerun-failed")
    assert "changed" in (step.detail or "")


def test_a_deployment_that_fails_because_of_the_code_sends_the_fix_to_code() -> None:
    """Found in the end-to-end run: the verification diagnosis said 'fix the code phase'
    (an SQLite connection used across threads), but the card offered Answer and Regenerate;
    four answers only changed the README and Regenerate said 'nothing to change'."""
    for status in (Status.NEEDS_INPUT, Status.IN_REVIEW):
        step = decide(
            given(
                status,
                Phase.DEPLOYMENT,
                questions=["The container answers 500 ..."],
                deploy_failing=True,
                deploy_code_fix=True,
            )
        )

        assert action(step) == ("post", "/p/todo/phases/deployment/deploy/fix-code")


@pytest.mark.parametrize(
    "line",
    [
        "Pre-check: the changed tests do NOT pass yet, so Accept will refuse this proposal.",
        # group-chat e2e run: a type-check crash was offered as "Accept proposal", three times
        "Pre-check: the changed tests would crash (type check), so Accept will refuse this "
        "proposal (after one automatic correction).",
    ],
)
def test_every_failed_pre_check_is_recognised(line: str) -> None:
    from aise.web.nextstep import precheck_failed

    assert precheck_failed(f"Proposed 3 hash-guarded test file changes.\n{line}")
    assert not precheck_failed("Proposed 1 change.\nPre-check: the changed tests pass.")
