"""What the developer should do next, as one card per page (see tasks/ui-redesign-plan.md).

`decide` is a pure function of a small, explicit input so that every rule can be tested with a
table; `phase_step` and `change_progress` gather that input from a project.
"""

from dataclasses import dataclass, field
from typing import Literal

from aise.phases.maintenance import Change, open_change, plan
from aise.web.explain import explain
from aise.workflow import Phase, PhaseState, Status, Workflow
from aise.workflow.phases import can_approve, can_revise, can_start

Tone = Literal["working", "input", "review", "error", "done", "blocked", "stale", "idle"]
Kind = Literal["post", "link", "view", "compose"]  # view: load into the artefact area

# how P5 phrases a finding that survived its repair (it arrives as a "question")
CHECK_FAILURE = "It remained after the one permitted"

START_LABELS = {
    Phase.REQUIREMENTS: "Generate requirements",
    Phase.DESIGN: "Generate the design",
    Phase.CODE: "Generate the code",
    Phase.TESTS: "Generate and run tests",
    Phase.DEPLOYMENT: "Generate the deployment",
}


@dataclass(frozen=True)
class Action:
    label: str
    kind: Kind
    target: str  # url for post/link; composer mode for compose
    style: Literal["primary", "approve", "secondary"] = "primary"


@dataclass(frozen=True)
class NextStep:
    tone: Tone
    title: str
    detail: str | None = None
    items: tuple[str, ...] = ()
    raw: str | None = None  # the precise error text, shown below the explanation
    action: Action | None = None
    secondary: tuple[Action, ...] = ()


@dataclass(frozen=True)
class StepInput:
    """Everything `decide` needs about one phase."""

    slug: str
    phase: Phase
    state: PhaseState
    busy: bool
    working_phase: Phase | None
    start_refused: str | None
    revise_refused: str | None
    approve_refused: str | None
    next_phase: Phase | None
    next_startable: bool
    failing_tests: int = 0  # tests phase: failed or erroneous tests in the latest run
    deploy_failing: bool = False
    self_review: bool = False
    proposal_fails: bool = False  # its own pre-check run failed (tests)
    problems: tuple[str, ...] = ()  # check errors that block approval (design)
    design_first: str | None = None  # code: the code agent said the design must change first
    test_fix: bool = False  # tests: a diagnosis of the latest run blames the tests themselves
    tests_outdated: bool = False  # tests: code or design changed since the latest run
    deploy_code_fix: bool = False  # deployment: a verification diagnosis asks the code to change


def decide(given: StepInput) -> NextStep:
    phase, state, base = given.phase, given.state, f"/p/{given.slug}"
    post = f"{base}/phases/{phase}"
    if given.busy:
        if given.working_phase is phase or state.status is Status.WORKING:
            return NextStep(
                "working",
                f"aise is working on {_name(phase)}",
                "Progress is shown on the right.",
            )
        where = given.working_phase
        return NextStep(
            "working",
            "aise is busy" + (f" with the {where}" if where else ""),
            "This phase waits until that step is done.",
            action=Action(f"Go to {where}", "link", f"{base}?phase={where}", "secondary")
            if where
            else None,
        )
    if state.proposal_id is not None and given.proposal_fails:
        # its own pre-check failed: accepting it again can only be refused (end-to-end run)
        return NextStep(
            "error",
            "The proposed change fails its own tests",
            "Discard it and describe the correction again.",
            raw=state.last_error,
            action=Action("Discard the proposal", "post", f"{post}/proposal/discard"),
        )
    if state.last_error and state.proposal_id is not None:
        # a refused Accept leaves its proposal waiting; repeating the last request would ask
        # the agent for a different change instead (tic-tac-toe walkthrough)
        why = explain(state.last_error)
        return NextStep(
            "error",
            why.summary,
            "The proposal is still waiting: accept it again once the cause is fixed, or "
            "discard it.",
            raw=state.last_error,
            action=Action("Show the proposal", "link", f"#proposal-{phase}"),
        )
    if state.last_error:
        why = explain(state.last_error)
        can_retry = (
            given.start_refused is None
            if state.status is Status.NOT_STARTED
            else given.revise_refused is None
        )
        # a failed generation (nothing exists yet) is always worth another attempt: the model
        # writes something different next time, and nothing would be lost
        fresh = state.status is Status.NOT_STARTED
        retry = (
            Action("Try again", "post", f"{post}/retry")
            if (why.retry or fresh) and can_retry
            else None
        )
        # a refused check may pass on a second attempt (or after aise itself was fixed), so
        # repeating the request stays available, only less prominent
        later = (
            (Action("Try again", "post", f"{post}/retry", "secondary"),)
            if retry is None and can_retry
            else ()
        )
        if "not code-generatable" in state.last_error:  # tic-tac-toe walkthrough
            design = Action("Go to the design", "link", f"{base}?phase={Phase.DESIGN}")
            return NextStep("error", why.summary, why.hint, raw=state.last_error, action=design)
        return NextStep(
            "error", why.summary, why.hint, raw=state.last_error, action=retry, secondary=later
        )
    if phase is Phase.DEPLOYMENT and given.deploy_code_fix and state.proposal_id is None:
        # end-to-end run: the diagnosis said 'fix the code phase', the card offered Answer
        # and Regenerate, and four rounds only changed the README
        return NextStep(
            "error",
            "The deployment fails because of the code",
            "The verification diagnosis below names a code defect and the fix it needs. aise "
            "can send exactly that request to the code phase; the deployment is verified "
            "again afterwards.",
            action=Action("Send the fix to code", "post", f"{post}/deploy/fix-code"),
            secondary=(Action("Verify again", "post", f"{post}/deploy/verify", "secondary"),),
        )
    if (
        phase is Phase.TESTS
        and given.failing_tests
        and given.tests_outdated
        and state.proposal_id is None
    ):
        return NextStep(
            "stale",
            f"{_count(given.failing_tests, 'test')} failed before the latest change",
            "The code or design changed since this run, so these failures and their diagnoses "
            "may be out of date. Run the failing tests again first.",
            action=Action("Run the failing tests again", "post", f"{post}/tests/rerun-failed"),
            secondary=(Action("Run all tests", "post", f"{post}/tests/run-all", "secondary"),),
        )
    if phase is Phase.TESTS and given.failing_tests and state.proposal_id is None:
        # before P5's generic "review the run evidence" question: name the failures
        title = (
            f"{_count(given.failing_tests, 'test')} fail{'s' if given.failing_tests == 1 else ''}"
        )
        run_again = Action("Run all tests again", "post", f"{post}/tests/run-all", "secondary")
        if given.test_fix:
            return NextStep(
                "error",
                title,
                "The diagnosis below found the defect in the tests, not in the code, and says "
                "how to correct them. aise can send exactly that correction.",
                action=Action("Let aise fix the tests", "post", f"{post}/fix-tests"),
                secondary=(
                    Action("Describe it yourself", "compose", "change", "secondary"),
                    run_again,
                ),
            )
        return NextStep(
            "error",
            title,
            "The diagnoses below say whether the test or the code is wrong. A code defect: "
            "click Send to code on it. A test defect: describe the correction here.",
            action=Action("Ask for a correction", "compose", "change"),
            secondary=(run_again,),
        )
    if (
        phase is Phase.DEPLOYMENT
        and state.status is Status.NEEDS_INPUT
        and state.questions
        and all(_is_deploy_check(question) for question in state.questions)
    ):
        # tic-tac-toe walkthrough: five check failures read as 'aise needs 5 answers'; their
        # one fix is to render the deployment again from the current approved inputs
        return NextStep(
            "error",
            "The deployment files do not match the current code",
            "aise checked the existing files and found these differences. Regenerating them "
            "from the approved requirements, design and code fixes all of them.",
            items=tuple(_deploy_check_text(question) for question in state.questions),
            action=Action("Regenerate the deployment", "post", f"{post}/update")
            if given.revise_refused is None
            else None,
        )
    if (
        state.status is Status.NEEDS_INPUT
        and state.questions
        and all(CHECK_FAILURE in question for question in state.questions)
    ):
        return NextStep(
            "error",
            "aise's own checks rejected its draft",
            "This is not a question for you: one repair attempt was not enough. Trying again "
            "writes a new draft with the corrected rules.",
            items=tuple(q.split(CHECK_FAILURE)[0].strip() for q in state.questions),
            action=Action("Try again", "post", f"{post}/retry")
            if given.revise_refused is None
            else None,
        )
    if state.status is Status.NEEDS_INPUT:
        return NextStep(
            "input",
            f"aise needs {_count(len(state.questions), 'answer')} before it can continue",
            "Answer on the right.",
            items=tuple(state.questions),
            action=Action("Answer the questions", "compose", "answer"),
            # P6 questions are usually fixed by rendering again from the current approved
            # inputs (tic-tac-toe walkthrough: a missing volume aise could now derive itself)
            secondary=(Action("Regenerate the deployment", "post", f"{post}/update", "secondary"),)
            if phase is Phase.DEPLOYMENT and given.revise_refused is None
            else (),
        )
    if state.proposal_id is not None and given.proposal_fails:
        return NextStep(
            "error",
            "The proposed change fails its own tests",
            "Discard it and describe the correction again.",
            action=Action("Discard the proposal", "post", f"{post}/proposal/discard"),
        )
    if state.proposal_id is not None:
        return NextStep(
            "review",
            "A proposal is waiting for your decision",
            "Compare before and after below.",
            action=Action("Show the proposal", "link", f"#proposal-{phase}"),
        )
    if state.status is Status.NOT_STARTED:
        if given.start_refused is None:
            return NextStep(
                "idle",
                f"Ready to start: {_name(phase)}",
                None,
                action=Action(START_LABELS[phase], "post", f"{post}/start"),
            )
        return NextStep("blocked", f"{_name(phase, True)} cannot start yet", given.start_refused)
    if phase is Phase.DEPLOYMENT and given.deploy_failing:
        return NextStep(
            "error",
            "The deployment does not pass its verification",
            "The diagnoses below say what failed.",
            action=Action("Ask for a correction", "compose", "change"),
            secondary=(Action("Verify again", "post", f"{post}/deploy/verify", "secondary"),),
        )
    # once the design changed, the code is stale and "Update" repeats the deferred request
    if given.design_first and state.status in (Status.IN_REVIEW, Status.APPROVED):
        # habit-tracker walkthrough: the code agent explained exactly which design change it
        # needed, but the card offered Approve and the change step counted as done
        return NextStep(
            "blocked",
            "The design must change first",
            given.design_first,
            action=Action("Ask the design to change", "post", f"{post}/design-first"),
        )
    if (problems := given.problems) and state.status in (
        Status.IN_REVIEW,
        Status.STALE,
        Status.APPROVED,  # approved before aise checked it (tic-tac-toe walkthrough)
    ):
        before = "the code can be generated" if state.status is Status.APPROVED else "approval"
        return NextStep(
            "error",
            f"{_count(len(problems), 'problem')} must be fixed before {before}",
            "aise found them itself; one click lets it repair exactly these.",
            items=problems,
            action=Action("Let aise fix them", "post", f"{post}/fix")
            if given.revise_refused is None
            else None,
        )
    if state.status is Status.STALE:
        reason = state.stale_reason
        cause = f"The {reason.phase} changed ({', '.join(reason.files)})." if reason else ""
        actions: tuple[Action, ...] = ()
        if given.approve_refused is None:
            keep = Action("Keep it as it is and approve", "post", f"{post}/approve", "secondary")
            actions = (keep,)
        return NextStep(
            "stale",
            f"{_name(phase, True)} out of date",
            f"{cause} Update it so it follows the change.".strip()
            + (f" First: {given.revise_refused}." if given.revise_refused else ""),
            action=Action(f"Update {_name(phase)}", "post", f"{post}/update")
            if given.revise_refused is None
            else None,
            secondary=actions,
        )
    if state.status is Status.IN_REVIEW:
        secondary = [Action("Show changes since approval", "view", f"{post}/review", "secondary")]
        if given.self_review:
            review = Action("Let aise review it", "post", f"{post}/self-review", "secondary")
            secondary.append(review)
        return NextStep(
            "review",
            f"Check {_name(phase)} and approve",
            None,
            action=Action("Approve", "post", f"{post}/approve", "approve")
            if given.approve_refused is None
            else None,
            secondary=tuple(secondary),
        )
    # approved
    if given.next_phase is not None and given.next_startable:
        return NextStep(
            "done",
            f"{_name(phase, True)} approved",
            f"Continue with the {given.next_phase}.",
            action=Action(f"Go to {given.next_phase}", "link", f"{base}?phase={given.next_phase}"),
        )
    return NextStep(
        "done",
        f"{_name(phase, True)} approved",
        None,
    )


_DEPLOY_CHECK = " (Request change, or edit and Verify)."


def _is_deploy_check(question: str) -> bool:
    return question.startswith("Fix ") and question.endswith(_DEPLOY_CHECK)


def _deploy_check_text(question: str) -> str:
    return question.removeprefix("Fix ").removesuffix(_DEPLOY_CHECK)


def phase_step(
    slug: str,
    workflow: Workflow,
    phase: Phase,
    *,
    busy: bool,
    failing_tests: int = 0,
    deploy_failing: bool = False,
    self_review: bool = False,
    problems: tuple[str, ...] = (),
    design_first: str | None = None,
    test_fix: bool = False,
    tests_outdated: bool = False,
    deploy_code_fix: bool = False,
) -> NextStep:
    states = workflow.status().phases
    order = list(Phase)
    index = order.index(phase)
    following = order[index + 1] if index + 1 < len(order) else None
    working = next((p for p, s in states.items() if s.status is Status.WORKING), None)
    return decide(
        StepInput(
            slug=slug,
            phase=phase,
            state=states[phase],
            busy=busy,
            working_phase=working,
            start_refused=can_start(states, phase),
            revise_refused=can_revise(states, phase),
            approve_refused=can_approve(states, phase),
            next_phase=following,
            next_startable=following is not None and states[following].status is Status.NOT_STARTED,
            failing_tests=failing_tests,
            deploy_failing=deploy_failing,
            self_review=self_review,
            proposal_fails=_proposal_fails(workflow, phase),
            problems=problems,
            design_first=design_first,
            test_fix=test_fix,
            tests_outdated=tests_outdated,
            deploy_code_fix=deploy_code_fix,
        )
    )


def _proposal_fails(workflow: Workflow, phase: Phase) -> bool:
    proposal = workflow.proposal(phase) if states_has_proposal(workflow, phase) else None
    return proposal is not None and precheck_failed(proposal.summary)


def precheck_failed(summary: str) -> bool:
    """The proposal's own pre-check failed: a red run or a type-check crash (group-chat e2e
    run: the crash wording was missed and Accept was offered three times)."""
    return "so Accept will refuse" in summary or "do NOT pass yet" in summary


def states_has_proposal(workflow: Workflow, phase: Phase) -> bool:
    return workflow.status().phases[phase].proposal_id is not None


@dataclass
class ChangeProgress:
    change: Change
    steps: list[tuple[str, str, str]] = field(default_factory=list)  # phase, purpose, state
    active: int = 0  # index of the step the developer works on
    waiting_in: str | None = None  # phase whose review/approval the change waits for
    complete: bool = False  # every step ran and its phase is approved


def change_progress(workflow: Workflow) -> ChangeProgress | None:
    """Where an open maintenance change stands. A step counts as done only once its phase is
    approved again; until then the developer works on it in that phase."""
    change = open_change(workflow.workspace)
    if change is None:
        return None
    states = workflow.status().phases
    steps = plan(change)
    ran = len(change.steps)
    active = ran
    waiting_in = None
    if ran:
        last = Phase(steps[ran - 1].phase)
        if states[last].status is not Status.APPROVED or states[last].proposal_id:
            active, waiting_in = ran - 1, last.value
    progress = ChangeProgress(change=change, active=active, waiting_in=waiting_in)
    for index, step in enumerate(steps):
        state = "done" if index < active else ("active" if index == active else "later")
        progress.steps.append((step.phase, step.purpose, state))
    progress.complete = active >= len(steps)
    return progress


def _name(phase: Phase, capital: bool = False) -> str:
    """'the tests', 'the design', … for titles that read naturally for every phase."""
    return phase.value.capitalize() if capital else f"the {phase.value}"


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}{'' if number == 1 else 's'}"
