from dataclasses import dataclass

from fastapi import APIRouter, Request
from fastapi.responses import Response

from aise.store import ArtifactKind, Workspace
from aise.store.errors import UnsafePathError
from aise.store.git import is_commit_hash
from aise.web.app import render
from aise.web.projects import ProjectError, ProjectRegistry
from aise.web.routes.phases import phase_of
from aise.workflow import Phase

router = APIRouter(prefix="/p/{slug}")

KINDS_OF_PHASE = {
    Phase.REQUIREMENTS: ArtifactKind.REQUIREMENTS,
    Phase.DESIGN: ArtifactKind.DIAGRAM,
    Phase.CODE: ArtifactKind.CODE,
    Phase.TESTS: ArtifactKind.TEST,
    Phase.DEPLOYMENT: ArtifactKind.DEPLOYMENT,
}


@dataclass
class FileDiff:
    path: str
    before_url: str  # "" when there is no before side
    after_url: str  # "" when the file was deleted
    changed: bool = True


@router.get("/history")
async def history(request: Request, slug: str) -> Response:
    registry: ProjectRegistry = request.app.state.projects
    project = registry.get(slug)
    commits = project.workflow.workspace.history(limit=200)
    return render(request, "partials/history.html", project=project, commits=commits)


@router.get("/commits/{sha}")
async def commit_view(request: Request, slug: str, sha: str) -> Response:
    if not is_commit_hash(sha):
        raise ProjectError(400, f"'{sha}' is not a commit hash.")
    registry: ProjectRegistry = request.app.state.projects
    project = registry.get(slug)
    workspace = project.workflow.workspace
    commits = workspace.history(limit=1000)
    index = next((i for i, c in enumerate(commits) if c.sha.startswith(sha)), None)
    if index is None:
        raise ProjectError(404, f"There is no commit {sha[:7]} in this project.")
    commit = commits[index]
    parent = commits[index + 1].sha if index + 1 < len(commits) else None
    diffs, other = [], []
    for path in commit.files:
        if not _is_artefact(workspace, path):
            other.append(path)
            continue
        before = _raw_url(slug, path, parent) if parent and workspace.read_at(parent, path) else ""
        after = _raw_url(slug, path, commit.sha) if workspace.read_at(commit.sha, path) else ""
        diffs.append(FileDiff(path=path, before_url=before, after_url=after))
    return render(
        request, "partials/commit.html", project=project, commit=commit, diffs=diffs, other=other
    )


@router.get("/phases/{name}/review")
async def review(request: Request, slug: str, name: str) -> Response:
    """The phase's artefacts at its last approval next to their current content."""
    phase = phase_of(name)
    registry: ProjectRegistry = request.app.state.projects
    project = registry.get(slug)
    workspace = project.workflow.workspace
    approved_sha = project.workflow.status().phases[phase].approved_sha
    diffs = []
    for path in workspace.files(KINDS_OF_PHASE[phase]):
        before_text = workspace.read_at(approved_sha, path) if approved_sha else None
        diffs.append(
            FileDiff(
                path=path,
                before_url=_raw_url(slug, path, approved_sha) if before_text is not None else "",
                after_url=_raw_url(slug, path, None),
                changed=before_text != workspace.read(path),
            )
        )
    return render(
        request,
        "partials/review.html",
        project=project,
        phase=phase,
        approved_sha=approved_sha,
        diffs=diffs,
    )


def _is_artefact(workspace: Workspace, path: str) -> bool:
    try:
        workspace.kind_of(path)
    except UnsafePathError:
        return False
    return not path.endswith(".gitkeep")


def _raw_url(slug: str, path: str, sha: str | None) -> str:
    return f"/p/{slug}/raw/{path}" + (f"?at={sha}" if sha else "")
