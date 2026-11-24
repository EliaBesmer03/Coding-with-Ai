"""P7 actions: repair drift in either direction and walk a change through the phases."""

from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import APIRouter, Form, Request
from fastapi.responses import Response

from aise.phases import maintenance
from aise.web.app import render
from aise.web.maintenance import maintenance_view
from aise.web.projects import Project, ProjectError, ProjectRegistry
from aise.workflow import GateError, WorkflowError

router = APIRouter(prefix="/p/{slug}")


def project_of(request: Request, slug: str) -> Project:
    registry: ProjectRegistry = request.app.state.projects
    return registry.get(slug)


@router.get("/tabs/maintenance")
async def maintenance_tab(request: Request, slug: str) -> Response:
    project = project_of(request, slug)
    view = maintenance_view(project.workflow, busy=project.busy(), note=project.maintenance_note)
    return render(request, "partials/maintenance.html", project=project, view=view)


def _background(
    request: Request, project: Project, work: Callable[[], Awaitable[str]], message: str
) -> Response:
    """Run a P7 action in the background; its result or error appears in the tab."""

    async def guarded() -> None:
        try:
            project.maintenance_note = await work()
        except (GateError, WorkflowError, ValueError) as exc:
            project.maintenance_note = f"Not done: {exc}"
        finally:
            # the tab shows only a notice meanwhile; refresh the rail, which reloads the tab
            project.publish("rail")

    project.ensure_idle()
    project.maintenance_note = None
    project.run(guarded)
    return render(request, "partials/notice.html", 202, message=message)


@router.post("/maintenance/design-follows-code")
async def design_follows_code(request: Request, slug: str) -> Response:
    project = project_of(request, slug)

    async def work() -> str:
        outcome = await maintenance.design_follows_code(project.workflow)
        return "Design proposal ready in the Diagrams tab: " + outcome.summary.splitlines()[0]

    return _background(request, project, work, "Computing design edits from the code…")


@router.post("/maintenance/code-follows-design")
async def code_follows_design(request: Request, slug: str) -> Response:
    project = project_of(request, slug)

    async def work() -> str:
        await maintenance.code_follows_design(project.workflow)
        return "The code phase received the drift findings; its proposal appears in the Code tab."

    return _background(request, project, work, "Asking the code phase to follow the design…")


@router.post("/maintenance/settle")
async def settle(request: Request, slug: str) -> Response:
    project = project_of(request, slug)

    async def work() -> str:
        report = await maintenance.settle(project.workflow)
        return "Code and design are in sync." if report.in_sync else "Drift remains."

    return _background(request, project, work, "Re-checking drift…")


@router.post("/maintenance/changes")
async def start_change(request: Request, slug: str, text: Annotated[str, Form()] = "") -> Response:
    project = project_of(request, slug)
    if not text.strip():
        raise ProjectError(400, "Describe the change, bug or new requirement.")

    async def work() -> str:
        change = await maintenance.start_change(project.workflow, text)
        return (
            f"{change.id} opened: {change.kind}, {change.category}, {change.version_impact}. "
            + ("Answer its questions." if change.questions else "Click Continue.")
        )

    return _background(request, project, work, "Classifying the request…")


@router.post("/maintenance/continue")
async def continue_change(request: Request, slug: str) -> Response:
    project = project_of(request, slug)

    async def work() -> str:
        _, message = await maintenance.continue_change(project.workflow)
        return message

    return _background(request, project, work, "Running the next step of the change…")


@router.post("/maintenance/answer")
async def answer(request: Request, slug: str, answers: Annotated[str, Form()] = "") -> Response:
    project = project_of(request, slug)
    if not answers.strip():
        raise ProjectError(400, "Write your answers first.")

    async def work() -> str:
        change = await maintenance.answer_change(project.workflow, answers)
        return f"{change.id} updated." + (" More questions." if change.questions else "")

    return _background(request, project, work, "Updating the change with your answers…")


@router.post("/maintenance/abandon")
async def abandon(request: Request, slug: str) -> Response:
    project = project_of(request, slug)

    async def work() -> str:
        change = await maintenance.abandon_change(project.workflow)
        return f"{change.id} abandoned; artefacts already changed stay as they are."

    return _background(request, project, work, "Abandoning the change…")
