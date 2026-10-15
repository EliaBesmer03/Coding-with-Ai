from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse, Response

from aise.store import ArtifactKind
from aise.store.errors import ArtifactFormatError
from aise.web.app import render
from aise.web.projects import Project, ProjectError, ProjectRegistry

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
    return render(request, "partials/requirements.html", project=project, doc=doc, problem=problem)


@router.get("/tabs/diagrams")
async def diagrams_tab(request: Request, slug: str) -> Response:
    project = project_of(request, slug)
    workspace = project.workflow.workspace
    diagrams = [(path, workspace.read(path)) for path in workspace.files(ArtifactKind.DIAGRAM)]
    return render(request, "partials/diagrams.html", project=project, diagrams=diagrams)


@router.get("/tabs/code")
async def code_tab(request: Request, slug: str) -> Response:
    project = project_of(request, slug)
    workspace = project.workflow.workspace
    groups = [(title, workspace.files(kind)) for title, kind in FILE_GROUPS]
    return render(request, "partials/files.html", project=project, groups=groups)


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
