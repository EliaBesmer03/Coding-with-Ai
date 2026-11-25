from typing import Annotated

from fastapi import APIRouter, Form, Request
from fastapi.responses import PlainTextResponse, Response

from aise.phases.design import DesignModel, DesignModelError, element_index, load_model
from aise.store import ArtifactKind, FileChange
from aise.store.errors import ArtifactFormatError, NothingToCommitError
from aise.store.trace import ELEMENT_ADDRESS, TRACE_ID
from aise.web.app import render
from aise.web.deployment import deployment_view
from aise.web.projects import Project, ProjectError, ProjectRegistry
from aise.web.routes.proposals import proposal_context
from aise.web.testing import testing_view
from aise.web.views import rail
from aise.workflow import Phase, Status

router = APIRouter(prefix="/p/{slug}")
FILE_GROUPS = (
    ("Source", ArtifactKind.CODE),
    ("Tests", ArtifactKind.TEST),
    ("Deployment", ArtifactKind.DEPLOYMENT),
)


def project_of(request: Request, slug: str) -> Project:
    registry: ProjectRegistry = request.app.state.projects
    return registry.get(slug)


@router.get("/tabs/requirements")
async def requirements_tab(request: Request, slug: str) -> Response:
    project = project_of(request, slug)
    try:
        doc, problem = project.workflow.workspace.requirements(), None
    except ArtifactFormatError as exc:
        doc, problem = None, str(exc)
    return render(
        request,
        "partials/requirements.html",
        project=project,
        doc=doc,
        problem=problem,
        **proposal_context(project, Phase.REQUIREMENTS),
    )


@router.get("/tabs/diagrams")
async def diagrams_tab(request: Request, slug: str) -> Response:
    project = project_of(request, slug)
    workspace = project.workflow.workspace
    paths = [p for p in workspace.files(ArtifactKind.DIAGRAM) if p.endswith(".mmd")]
    diagrams = [(path, workspace.read(path)) for path in sorted(paths, key=_view_order)]
    try:
        model, problem = load_model(workspace), None
    except DesignModelError as exc:
        model, problem = None, str(exc)
    return render(
        request,
        "partials/diagrams.html",
        project=project,
        diagrams=diagrams,
        decisions=model.decisions if model else [],
        model_problem=problem,
        is_trace_link=is_trace_link,
        can_self_review=next(v for v in rail(project) if v.phase is Phase.DESIGN).can_self_review,
        elements=_element_index(model),
        **proposal_context(project, Phase.DESIGN),
    )


def _element_index(model: DesignModel | None) -> dict[str, dict[str, str]]:
    return element_index(model) if model else {}


_VIEWS = ("design/use-case", "design/class", "design/sequence-", "design/component",
          "design/deployment")  # fmt: skip


def _view_order(path: str) -> tuple[int, str]:
    """Use cases → classes → sequences → components → deployment, then anything else."""
    rank = next((i for i, view in enumerate(_VIEWS) if path.startswith(view)), len(_VIEWS))
    return rank, path


def is_trace_link(value: str) -> bool:
    return bool(TRACE_ID.match(value) or ELEMENT_ADDRESS.match(value))


@router.get("/tabs/code")
async def code_tab(request: Request, slug: str) -> Response:
    project = project_of(request, slug)
    workspace = project.workflow.workspace
    groups = [(title, workspace.files(kind)) for title, kind in FILE_GROUPS]
    return render(
        request,
        "partials/files.html",
        project=project,
        groups=groups,
        **proposal_context(project, Phase.CODE),
    )


@router.get("/tabs/tests")
async def tests_tab(request: Request, slug: str) -> Response:
    project = project_of(request, slug)
    phases = project.workflow.status().phases
    review = next(view for view in rail(project) if view.phase is Phase.TESTS)
    view = testing_view(
        project.workflow.workspace,
        project.workflow.proposal(Phase.TESTS),
        busy=project.busy(),
        can_revise=review.can_revise,
        phase_status=phases[Phase.TESTS].status.value,
    )
    return render(
        request,
        "partials/tests.html",
        project=project,
        view=view,
        is_trace_link=is_trace_link,
        **proposal_context(project, Phase.TESTS),
    )


@router.get("/tabs/deploy")
async def deploy_tab(request: Request, slug: str) -> Response:
    project = project_of(request, slug)
    views = {view.phase: view for view in rail(project)}
    view = deployment_view(
        project.workflow.workspace,
        project.workflow.adapter,
        project.workflow.proposal(Phase.DEPLOYMENT),
        busy=project.busy(),
        can_revise=views[Phase.DEPLOYMENT].can_revise,
        code_can_revise=views[Phase.CODE].can_revise,
    )
    return render(
        request,
        "partials/deploy.html",
        project=project,
        view=view,
        **proposal_context(project, Phase.DEPLOYMENT),
    )


@router.get("/raw/{path:path}")
async def raw(request: Request, slug: str, path: str, at: str | None = None) -> Response:
    """Plain text for CodeMirror and diffs; never embedded into HTML."""
    workspace = project_of(request, slug).workflow.workspace
    if at is not None:
        text = workspace.read_at(at, path)
    else:
        try:
            text = workspace.read(path)
        except FileNotFoundError:
            text = None
    if text is None:
        raise ProjectError(404, f"'{path}' does not exist{' at that commit' if at else ''}.")
    return PlainTextResponse(text)


@router.get("/edit/{path:path}")
async def editor(request: Request, slug: str, path: str) -> Response:
    """Editor shell only: CodeMirror fetches the text from /raw (never embedded in HTML)."""
    project = project_of(request, slug)
    workspace = project.workflow.workspace
    kind = workspace.kind_of(path)  # allowlist: unsafe → 400
    tags = [ref for ref in workspace.trace_index().refs if ref.path == path]
    return render(
        request,
        "partials/editor.html",
        project=project,
        path=path,
        is_diagram=kind is ArtifactKind.DIAGRAM,
        tags=tags,
    )


@router.post("/files/{path:path}")
async def save(
    request: Request, slug: str, path: str, content: Annotated[str, Form()] = ""
) -> Response:
    project = project_of(request, slug)
    project.ensure_idle()
    before = {phase: state.status for phase, state in project.workflow.status().phases.items()}
    try:
        commit = await project.workflow.save_edit([FileChange(path=path, content=content)])
    except NothingToCommitError:
        return render(request, "partials/notice.html", message="No changes to save.")
    states = project.workflow.status().phases
    now_stale = [
        phase for phase, state in states.items()
        if state.status is Status.STALE and before[phase] is not Status.STALE
    ]  # fmt: skip
    return render(
        request,
        "partials/saved.html",
        project=project,
        path=path,
        sha=commit.sha[:7],
        stale=now_stale,
        drift=states[Phase.DESIGN].drift_suspected is not None,
    )


@router.post("/sync")
async def sync(request: Request, slug: str) -> Response:
    """Adopt edits made outside aise (e.g. in VS Code). Also sent whenever the browser window
    regains focus, so a running step is not an error: the check simply waits."""
    project = project_of(request, slug)
    if project.busy():
        message = "Outside edits are checked after the running step."
        return render(request, "partials/notice.html", message=message)
    adoption = await project.workflow.sync_hand_edits()
    if adoption is None or adoption.commit is None:
        return render(request, "partials/notice.html", message="No changes outside aise.")
    message = f"Adopted your edits: {', '.join(adoption.commit.files)}."
    if adoption.ignored:
        message += f" Not part of the project: {', '.join(adoption.ignored)}."
    return render(request, "partials/notice.html", message=message)
