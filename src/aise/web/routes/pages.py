from typing import Annotated

from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse, Response

from aise.store.errors import StoreError
from aise.web.app import error_response, render
from aise.web.projects import ProjectError, ProjectRegistry

router = APIRouter()


def registry(request: Request) -> ProjectRegistry:
    projects: ProjectRegistry = request.app.state.projects
    return projects


@router.get("/")
async def index(request: Request) -> Response:
    return render(request, "index.html", projects=registry(request).list())


@router.post("/projects")
async def create_project(
    request: Request,
    name: Annotated[str, Form()] = "",
    description: Annotated[str, Form()] = "",
) -> Response:
    try:
        project = registry(request).create(name, description)
    except ProjectError as exc:
        return error_response(request, exc.status_code, exc.message)
    return RedirectResponse(f"/p/{project.slug}", status_code=303)


@router.post("/p/{slug}/export")
async def export(request: Request, slug: str) -> Response:
    """Copy the project's artefacts and full git history to showcases/<slug>/."""
    project = registry(request).get(slug)
    project.ensure_idle()
    target = request.app.state.settings.showcases / slug
    try:
        project.workflow.workspace.export(target)
    except StoreError as exc:
        return error_response(request, 409, f"Export refused: {exc}")
    message = f"Exported to {target} (artefacts + history.bundle)."
    return render(request, "partials/notice.html", message=message)
