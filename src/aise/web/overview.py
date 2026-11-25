"""The project overview: one tile per phase with its status and one key number."""

from dataclasses import dataclass

from aise.phases.design import DesignModelError, load_model
from aise.store import ArtifactKind
from aise.store.errors import ArtifactFormatError
from aise.web.deployment import deployment_view
from aise.web.projects import Project
from aise.web.testing import testing_view
from aise.web.views import LABELS
from aise.workflow import Phase, Status


@dataclass(frozen=True)
class Tile:
    phase: Phase
    status: str  # Status value, for the icon and colour
    label: str  # "approved", "in review", ...
    metric: str  # one key number, e.g. "8 requirements"
    alert: str | None = None  # what needs the developer, e.g. "2 questions"


def tiles(project: Project) -> list[Tile]:
    workflow = project.workflow
    states = workflow.status().phases
    result = []
    for phase in Phase:
        state = states[phase]
        metric = "—" if state.status is Status.NOT_STARTED else _metric(project, phase)
        alert = None
        if state.last_error:
            alert = "last run failed"
        elif state.questions:
            alert = f"{len(state.questions)} question{'s' if len(state.questions) != 1 else ''}"
        elif state.proposal_id:
            alert = "proposal waiting"
        elif state.status is Status.STALE:
            alert = "out of date"
        result.append(Tile(phase, state.status.value, LABELS[state.status.value], metric, alert))
    return result


def _metric(project: Project, phase: Phase) -> str:
    workflow = project.workflow
    workspace = workflow.workspace
    try:
        if phase is Phase.REQUIREMENTS:
            count = len(workspace.requirements().requirements)
            return f"{count} requirement{'s' if count != 1 else ''}"
        if phase is Phase.DESIGN:
            diagrams = [p for p in workspace.files(ArtifactKind.DIAGRAM) if p.endswith(".mmd")]
            model = load_model(workspace)
            if model is None:  # diagrams written without a design model
                return f"{len(diagrams)} diagrams"
            return f"{len(diagrams)} diagrams · {len(model.decisions)} decisions"
        if phase is Phase.CODE:
            files = [p for p in workspace.files(ArtifactKind.CODE) if p.endswith(".py")]
            return f"{len(files)} source files"
        if phase is Phase.TESTS:
            view = testing_view(
                workspace,
                workflow.proposal(phase),
                busy=project.busy(),
                can_revise=False,
                phase_status=workflow.status().phases[phase].status.value,
            )
            latest = view.full or view.selected
            if latest is None:
                return f"{len(view.scenarios)} scenarios, not run"
            counts = latest.counts
            total = sum(counts.values())
            if not total:
                return "no test results (run failed)"
            return f"{counts['passed']}/{total} tests pass"
        deploy = deployment_view(
            workspace,
            workflow.adapter,
            workflow.proposal(phase),
            busy=project.busy(),
            can_revise=False,
            code_can_revise=False,
        )
        return {
            "current": "verified in Docker",
            "failing": "verification failed",
            "stale": "needs a new verification",
        }.get(deploy.state, deploy.state.replace("_", " "))
    except (ArtifactFormatError, DesignModelError, ValueError, OSError):
        return "cannot be read"
