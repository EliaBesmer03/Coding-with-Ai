"""Change records (.aise/changes/CHG-n.json), intake validation and the change report."""

import json
import re
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

from aise.phases.maintenance.models import (
    Category,
    Change,
    ChangeKind,
    ChangeReport,
    CodeDrift,
    PhaseReport,
    Reproduction,
    StepPhase,
    VersionImpact,
)
from aise.store import Author, FileChange, Workspace
from aise.store.errors import UnsafePathError

ORDER: tuple[StepPhase, ...] = ("requirements", "design", "code", "tests", "deployment")
EARLIEST: dict[ChangeKind, StepPhase] = {
    "requirement": "requirements",
    "design": "design",
    "code": "code",
    "bug": "tests",
}
CHANGES_DIR = ".aise/changes"
_ID = re.compile(r"^CHG-([1-9][0-9]*)\.json$")
DEFAULTS: dict[StepPhase, str] = {
    "requirements": "Update the requirements for change {id}: {text}",
    "design": "Update the design (all affected diagrams) for change {id}: {text}",
    "code": "Update the code so it follows the approved design for change {id}: {text}",
    "tests": "Update and re-run the tests for change {id} so they check the changed "
    "requirements and design: {text}",
    "deployment": "Regenerate from current inputs",
}


class IntakeOutput(BaseModel):
    """What the intake agent returns (validated and completed by trusted code)."""

    kind: ChangeKind
    category: Category
    version_impact: VersionImpact
    rationale: str
    earliest_phase: StepPhase
    instructions: dict[StepPhase, str] = Field(default_factory=dict)
    reproduction: Reproduction | None = None
    questions: list[str] = Field(default_factory=list)


def new_change(workspace: Workspace, text: str, intake: IntakeOutput, start_sha: str) -> Change:
    """Build a change from the intake; earliest phase and missing instructions are fixed by code."""
    change_id = f"CHG-{next_number(workspace)}"
    earliest = EARLIEST[intake.kind]
    questions = [q.strip() for q in intake.questions if q.strip()]
    if intake.kind == "bug" and intake.reproduction is None and not questions:
        questions = ["What exactly do you do, what should happen and what happens instead?"]
    instructions: dict[StepPhase, str] = {}
    for phase in ORDER[ORDER.index(earliest) :]:
        given = " ".join(intake.instructions.get(phase, "").split())
        instructions[phase] = given or DEFAULTS[phase].format(id=change_id, text=text)
    instructions["deployment"] = DEFAULTS["deployment"]  # deterministic P6 action
    if intake.kind == "bug":  # the fix comes after the regression test, though code < tests
        given = " ".join(intake.instructions.get("code", "").split())
        instructions["code"] = given or (
            f"Fix bug {change_id} in the code so the failing regression test passes: {text}"
        )
    if intake.kind == "bug" and intake.reproduction is not None:
        repro = intake.reproduction
        instructions["tests"] = (
            f"Add a regression test for bug {change_id} that reproduces it and FAILS on the "
            f"current code. Steps: {repro.steps} Expected: {repro.expected} "
            f"Observed: {repro.observed} Keep the test in the suite after the fix."
        )
    return Change(
        id=change_id,
        text=text,
        kind=intake.kind,
        category=intake.category,
        version_impact=intake.version_impact,
        rationale=intake.rationale.strip() or intake.kind,
        earliest_phase=earliest,
        instructions=instructions,
        reproduction=intake.reproduction,
        status="needs_input" if questions else "open",
        questions=questions,
        start_sha=start_sha,
        created=datetime.now(UTC),
    )


def next_number(workspace: Workspace) -> int:
    return max((_number(p) for p in _files(workspace)), default=0) + 1


def load_changes(workspace: Workspace) -> list[Change]:
    changes = []
    for path in sorted(_files(workspace), key=_number):
        try:
            changes.append(Change.model_validate_json(path.read_text()))
        except ValidationError:
            continue
    return changes


def open_change(workspace: Workspace) -> Change | None:
    return next(
        (c for c in reversed(load_changes(workspace)) if c.status in ("open", "needs_input")), None
    )


def save_change(workspace: Workspace, change: Change, author: Author, reason: str) -> None:
    path = f"{CHANGES_DIR}/{change.id}.json"
    content = json.dumps(change.model_dump(mode="json"), indent=2, sort_keys=True) + "\n"
    workspace.save_system([FileChange(path=path, content=content)], author, reason)


def change_report(
    workspace: Workspace,
    change: Change,
    statuses: dict[StepPhase, str],
    drift_after: CodeDrift | None,
) -> ChangeReport:
    """Which artefacts and trace ids changed in which phase since the change started."""
    commits = []
    for commit in workspace.history(limit=500):
        if commit.sha == change.start_sha:
            break
        commits.append(commit)
    by_phase: dict[StepPhase, PhaseReport] = {
        phase: PhaseReport(phase=phase, status=statuses.get(phase, "unknown")) for phase in ORDER
    }
    index = workspace.trace_index()
    for commit in reversed(commits):
        for path in commit.files:
            phase = _phase_of(workspace, path)
            if phase is None:
                continue
            report = by_phase[phase]
            if path not in report.files:
                report.files.append(path)
            if commit.sha[:7] not in report.commits:
                report.commits.append(commit.sha[:7])
    for report in by_phase.values():
        ids: set[str] = set()
        for ref in index.refs:
            if ref.path in report.files:
                ids |= set(ref.ids)
                if ref.element:
                    ids.add(ref.element)
        report.trace_ids = sorted(ids)
        report.files.sort()
    return ChangeReport(change=change, phases=list(by_phase.values()), drift_after=drift_after)


_KIND_PHASE: dict[str, StepPhase] = {
    "requirements": "requirements",
    "diagram": "design",
    "code": "code",
    "test": "tests",
    "deployment": "deployment",
}


def _phase_of(workspace: Workspace, path: str) -> StepPhase | None:
    try:
        kind = workspace.kind_of(path)
    except UnsafePathError:
        return None
    return _KIND_PHASE.get(kind.value)


def _files(workspace: Workspace) -> list[Path]:
    directory = workspace.root / CHANGES_DIR
    if not directory.is_dir():
        return []
    return [p for p in directory.iterdir() if p.is_file() and _ID.match(p.name)]


def _number(path: Path) -> int:
    match = _ID.match(path.name)
    return int(match.group(1)) if match else 0
