from typing import Annotated

from fastapi import APIRouter, Form, Request
from fastapi.responses import Response

from aise.web.app import render
from aise.web.projects import Project, ProjectError, ProjectRegistry
from aise.web.views import rail
from aise.workflow import GateError, Phase
from aise.workflow.phases import can_revise, can_start

router = APIRouter(prefix="/p/{slug}")


def project_of(request: Request, slug: str) -> Project:
    registry: ProjectRegistry = request.app.state.projects
    return registry.get(slug)


def phase_of(name: str) -> Phase:
    try:
        return Phase(name)
    except ValueError as exc:
        raise ProjectError(404, f"There is no phase '{name}'.") from exc


def rail_response(request: Request, project: Project, status_code: int = 200) -> Response:
    return render(request, "partials/rail.html", status_code, project=project, phases=rail(project))


@router.get("")
async def project_page(request: Request, slug: str) -> Response:
    project = project_of(request, slug)
    return render(
        request,
        "project.html",
        project=project,
        info=project.workflow.workspace.info,
        phases=rail(project),
        messages=project.workflow.conversations.read("orchestrator"),
        focus_phases=list(Phase),
    )


@router.get("/rail")
async def rail_fragment(request: Request, slug: str) -> Response:
    return rail_response(request, project_of(request, slug))


@router.post("/phases/{name}/start")
async def start(request: Request, slug: str, name: str) -> Response:
    project, phase = project_of(request, slug), phase_of(name)
    _refuse(can_start(project.workflow.status().phases, phase))
    project.run(lambda: project.workflow.start(phase))
    return rail_response(request, project, 202)


@router.post("/phases/{name}/revise")
async def revise(
    request: Request, slug: str, name: str, instruction: Annotated[str, Form()] = ""
) -> Response:
    project, phase = project_of(request, slug), phase_of(name)
    if not instruction.strip():
        raise ProjectError(400, "Tell the agent what to change.")
    _refuse(can_revise(project.workflow.status().phases, phase))
    project.run(lambda: project.workflow.revise(phase, instruction.strip()))
    return rail_response(request, project, 202)


@router.post("/phases/{name}/approve")
async def approve(request: Request, slug: str, name: str) -> Response:
    project, phase = project_of(request, slug), phase_of(name)
    project.ensure_idle()
    await project.workflow.approve(phase)
    return rail_response(request, project)


def _refuse(reason: str | None) -> None:
    if reason is not None:
        raise GateError(reason)
