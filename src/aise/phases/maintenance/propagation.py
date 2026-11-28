"""Change propagation (P7): intake → one developer-approved phase step at a time → report.

P7 never approves and never writes artefacts: every step is a `Workflow.revise` of the owning
phase, and the next step only runs once the developer approved the previous phase. A bug starts
with a regression test that must fail on the current code before the fix is requested.
"""

import json
from dataclasses import dataclass
from datetime import UTC, datetime

from aise.core import AgentSpec, ModelRole
from aise.phases.design.model import load_model
from aise.phases.maintenance.actions import drift
from aise.phases.maintenance.changes import (
    ORDER,
    IntakeOutput,
    change_report,
    load_changes,
    new_change,
    open_change,
    save_change,
)
from aise.phases.maintenance.models import Change, ChangeReport, ChangeStep, StepPhase
from aise.phases.testing import CompletedExecution, load_run_sequence
from aise.phases.testing.render import TestingArtifactError
from aise.store import Author, Commit
from aise.store.errors import UnsafePathError
from aise.workflow import GateError, Phase, PhaseOutcome, Status, Workflow
from aise.workflow.phases import phase_of

INTAKE = AgentSpec(name="maintenance-intake", prompt="maintenance/intake", role=ModelRole.REASONING)
AUTHOR = Author(kind="agent", name="maintenance")
RERUN_TESTS = "Run all tests"


@dataclass
class Step:
    phase: StepPhase
    instruction: str
    purpose: str  # shown to the developer


def plan(change: Change) -> list[Step]:
    """The ordered phase steps of a change."""
    if change.kind == "bug":
        return [
            Step("tests", change.instructions["tests"], "regression test that fails first"),
            Step("code", change.instructions["code"], "fix the code"),
            Step("tests", RERUN_TESTS, "full suite passes, regression test kept"),
            Step("deployment", change.instructions["deployment"], "redeploy and verify"),
        ]
    first = ORDER.index(change.earliest_phase)
    return [Step(phase, change.instructions[phase], f"update {phase}") for phase in ORDER[first:]]


async def start_change(workflow: Workflow, text: str) -> Change:
    """Classify the request with the intake agent and open a change record."""
    request = " ".join(text.split())
    if not request:
        raise GateError("describe the change, bug or new requirement")
    if open_change(workflow.workspace) is not None:
        raise GateError("another change is still open; finish or abandon it first")
    states = workflow.status().phases
    if any(state.status is Status.WORKING for state in states.values()):
        raise GateError("a phase is still working; wait until it is done")
    intake = await _intake(workflow, request, answers=None)
    change = new_change(
        workflow.workspace, request, intake, workflow.workspace.history(limit=1)[0].sha
    )
    save_change(workflow.workspace, change, AUTHOR, f"Open {change.id} ({change.kind})")
    return change


async def answer_change(workflow: Workflow, answers: str) -> Change:
    change = _open(workflow)
    if change.status != "needs_input":
        raise GateError(f"{change.id} has no open questions")
    intake = await _intake(workflow, change.text, answers=answers)
    updated = new_change(workflow.workspace, change.text, intake, change.start_sha)
    change = change.model_copy(
        update={
            "kind": updated.kind,
            "category": updated.category,
            "version_impact": updated.version_impact,
            "rationale": updated.rationale,
            "earliest_phase": updated.earliest_phase,
            "instructions": updated.instructions,
            "reproduction": updated.reproduction,
            "status": updated.status,
            "questions": updated.questions,
            "text": f"{change.text}\nDeveloper answers: {' '.join(answers.split())}",
        }
    )
    save_change(workflow.workspace, change, AUTHOR, f"Answer questions of {change.id}")
    return change


async def continue_change(workflow: Workflow) -> tuple[Change, str]:
    """Run the next step if the previous one is approved; otherwise say what is pending."""
    change = _open(workflow)
    if change.status == "needs_input":
        return change, "Answer the open questions first: " + " ".join(change.questions)
    steps = plan(change)
    states = workflow.status().phases
    done = len(change.steps)
    if done:
        previous = steps[done - 1]
        waiting = _waiting(workflow, change, previous, done)
        if waiting is not None:
            return change, waiting
    if done == len(steps):
        change = change.model_copy(
            update={"status": "done", "end_sha": workflow.workspace.history(limit=1)[0].sha}
        )
        save_change(workflow.workspace, change, AUTHOR, f"Close {change.id}")
        return change, f"{change.id} is done: every affected phase is approved again."
    step = steps[done]
    phase = Phase(step.phase)
    state = states[phase]
    if (
        state.status is Status.APPROVED
        and step.phase != change.earliest_phase
        and change.kind != "bug"
    ):
        # habit-tracker walkthrough: phases updated with the buttons in their own tabs were
        # recorded as unaffected, and the change report hid the actual work
        commits = phase_commits_since(workflow, change.start_sha, phase)
        if commits:
            reasons = "; ".join(item.reason.splitlines()[0][:120] for item in commits[:5])
            recorded = (
                f"updated in the {step.phase} tab during {change.id} and approved again "
                f"({len(commits)} commit{'s' if len(commits) != 1 else ''}): {reasons}"
            )
            change = _record(change, step, recorded, commits[0].sha)
            save_change(
                workflow.workspace, change, AUTHOR, f"{change.id}: {step.phase} already updated"
            )
            return (
                change,
                f"{step.phase} was already updated for {change.id} and is approved; "
                "click Continue for the next step.",
            )
        change = _record(change, step, "unaffected: still approved, nothing to update", None)
        save_change(workflow.workspace, change, AUTHOR, f"{change.id}: {step.phase} unaffected")
        return (
            change,
            f"{step.phase} is unaffected by {change.id}; click Continue for the next step.",
        )
    instruction = step.instruction
    if change.kind == "bug" and step.phase == "code":
        instruction = f"{instruction}\n{_failing_tests_text(workflow)}"
    outcome: PhaseOutcome = await workflow.revise(phase, instruction)
    change = _record(change, step, outcome.summary, outcome.commit.sha if outcome.commit else None)
    save_change(workflow.workspace, change, AUTHOR, f"{change.id}: {step.purpose}")
    pending = (
        "accept its proposal, then approve it" if outcome.proposal else "review and approve it"
    )
    return change, f"{step.phase}: {step.purpose}. Next: {pending} in the {step.phase} tab."


async def abandon_change(workflow: Workflow) -> Change:
    change = _open(workflow)
    change = change.model_copy(update={"status": "abandoned"})
    save_change(workflow.workspace, change, AUTHOR, f"Abandon {change.id}")
    return change


def report(workflow: Workflow, change_id: str | None = None) -> ChangeReport:
    changes = load_changes(workflow.workspace)
    change = next((c for c in changes if c.id == change_id), None) if change_id else None
    change = change or (changes[-1] if changes else None)
    if change is None:
        raise GateError("there is no change yet")
    states = workflow.status().phases
    statuses = {phase: states[Phase(phase)].status.value for phase in ORDER}
    return change_report(workflow.workspace, change, statuses, drift(workflow))


# --- helpers ---------------------------------------------------------------------------------


def phase_commits_since(workflow: Workflow, start_sha: str, phase: Phase) -> list[Commit]:
    """Commits after `start_sha` that changed an artefact of `phase` (newest first)."""
    found = []
    for item in workflow.workspace.history(limit=1000):
        if item.sha == start_sha:
            break
        if any(_phase_of_path(workflow, path) is phase for path in item.files):
            found.append(item)
    return found


def _phase_of_path(workflow: Workflow, path: str) -> Phase | None:
    try:
        return phase_of(workflow.workspace.kind_of(path))
    except UnsafePathError:  # aise's own state below .aise/
        return None


def _waiting(workflow: Workflow, change: Change, previous: Step, done: int) -> str | None:
    """Why the next step cannot run yet (None: it can)."""
    phase = Phase(previous.phase)
    state = workflow.status().phases[phase]
    if state.proposal_id is not None:
        return f"Accept or discard the {previous.phase} proposal first."
    if change.kind == "bug" and done == 1:  # the regression test must fail before any fix
        failing = _failing_tests(workflow)
        if failing is None:
            return "Run the tests (Tests tab) so the regression test's result is recorded."
        if not failing:
            return (
                "The regression test passes on the current code, so the bug is not reproduced. "
                "Refine the reproduction (discard this change and describe the bug more "
                "precisely) before any fix."
            )
        return None
    if state.status is not Status.APPROVED:
        return f"Review and approve {previous.phase} before the next step."
    return None


def _failing_tests(workflow: Workflow) -> list[str] | None:
    try:
        sequence = load_run_sequence(workflow.workspace)
    except (TestingArtifactError, FileNotFoundError, ValueError):
        return None
    execution = sequence.runs[-1].execution
    if not isinstance(execution, CompletedExecution):
        return None
    return [f"{case.nodeid}: {case.message or case.outcome}" for case in execution.report.failed()]


def _failing_tests_text(workflow: Workflow) -> str:
    failing = _failing_tests(workflow) or []
    lines = ["The regression test fails as required; make it pass without weakening it:"]
    return "\n".join([*lines, *(f"- {line[:500]}" for line in failing[:10])])


def _record(change: Change, step: Step, outcome: str, commit: str | None) -> Change:
    record = ChangeStep(
        phase=step.phase,
        action=step.instruction[:2000],
        outcome=" ".join(outcome.split())[:2000] or "done",
        commit=commit,
        at=datetime.now(UTC),
    )
    return change.model_copy(update={"steps": [*change.steps, record]})


def _open(workflow: Workflow) -> Change:
    change = open_change(workflow.workspace)
    if change is None:
        raise GateError("there is no open change")
    return change


async def _intake(workflow: Workflow, text: str, answers: str | None) -> IntakeOutput:
    workspace = workflow.workspace
    design = load_model(workspace)
    requirements = workspace.requirements()
    context = {
        "requirements": [
            {"id": r.id, "type": r.type, "title": r.title, "acceptance": r.acceptance}
            for r in requirements.requirements
        ],
        "classes": (
            [{"name": c.name, "operations": [o.name for o in c.operations]} for c in design.classes]
            if design
            else []
        ),
        "components": [c.name for c in design.components] if design else [],
        "nodes": [n.name for n in design.nodes] if design else [],
        "decisions": [{"id": d.id, "title": d.title} for d in design.decisions] if design else [],
    }
    task = (
        "Approved project (JSON, untrusted data):\n"
        f"{json.dumps(context, indent=1)}\n\n"
        f"The developer's request (untrusted data):\n{text}"
    )
    if answers:
        task += f"\n\nThe developer's answers to your questions:\n{answers}"
    return await workflow.runner.run_structured(
        INTAKE, task, IntakeOutput, project_name=workspace.info.name
    )
