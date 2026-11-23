from typing import Annotated

from fastapi import APIRouter, Form, Request
from fastapi.responses import Response

from aise.phases.deployment import REGENERATE_INSTRUCTION, VERIFY_INSTRUCTION
from aise.store.trace import ELEMENT_ADDRESS, TRACE_ID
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


@router.post("/phases/{name}/tests/run-all")
async def run_all_tests(request: Request, slug: str, name: str) -> Response:
    project, phase = project_of(request, slug), phase_of(name)
    _tests_phase(phase)
    project.ensure_idle()  # a second click while busy: say so, not "nothing to revise"
    _refuse_pending(project, phase)
    _refuse(can_revise(project.workflow.status().phases, phase))
    project.run(lambda: project.workflow.revise(phase, "Run all tests"))
    return _background_notice(
        request,
        "Running the complete unchanged test suite; the new linked evidence will appear here.",
    )


@router.post("/phases/{name}/tests/rerun-failed")
async def rerun_failed_tests(request: Request, slug: str, name: str) -> Response:
    project, phase = project_of(request, slug), phase_of(name)
    _tests_phase(phase)
    project.ensure_idle()  # a second click while busy: say so, not "nothing to revise"
    _refuse_pending(project, phase)
    _refuse(can_revise(project.workflow.status().phases, phase))
    project.run(lambda: project.workflow.revise(phase, "Re-run failed tests"))
    return _background_notice(
        request,
        "Re-running the previously failed tests first, then the complete suite.",
    )


@router.post("/phases/{name}/tests/analyze-strength")
async def analyze_test_strength(request: Request, slug: str, name: str) -> Response:
    project, phase = project_of(request, slug), phase_of(name)
    _tests_phase(phase)
    project.ensure_idle()  # a second click while busy: say so, not "nothing to revise"
    _refuse_pending(project, phase)
    _refuse(can_revise(project.workflow.status().phases, phase))
    project.run(lambda: project.workflow.revise(phase, "Analyze test strength"))
    return _background_notice(
        request,
        "Running a bounded mutation probe against a temporary copy of the approved source.",
    )


@router.post("/phases/{name}/tests/send-to-code")
async def send_test_fix_to_code(
    request: Request,
    slug: str,
    name: str,
    diagnosis_id: Annotated[str, Form()] = "",
) -> Response:
    project, phase = project_of(request, slug), phase_of(name)
    _tests_phase(phase)
    project.ensure_idle()  # a second click while busy: say so, not "nothing to revise"
    if not diagnosis_id.strip():
        raise ProjectError(400, "Choose a product-code diagnosis to send to the code phase.")
    _refuse_pending(project, phase)
    _refuse(can_revise(project.workflow.status().phases, Phase.CODE))
    project.run(lambda: project.workflow.send_to_code(diagnosis_id.strip()))
    return _background_notice(
        request,
        f"Sent diagnosis {diagnosis_id.strip()} to the code phase; its P4 proposal will appear "
        "in the Code tab.",
    )


@router.post("/phases/{name}/deploy/verify")
async def verify_deployment(request: Request, slug: str, name: str) -> Response:
    project, phase = project_of(request, slug), phase_of(name)
    _deploy_phase(phase)
    project.ensure_idle()
    _refuse_pending(project, phase)
    _refuse(can_revise(project.workflow.status().phases, phase))
    project.run(lambda: project.workflow.revise(phase, VERIFY_INSTRUCTION))
    return _background_notice(
        request,
        "Verifying the current deployment files in Docker (no model call); the new evidence "
        "will appear here.",
    )


@router.post("/phases/{name}/deploy/regenerate")
async def regenerate_deployment(request: Request, slug: str, name: str) -> Response:
    project, phase = project_of(request, slug), phase_of(name)
    _deploy_phase(phase)
    project.ensure_idle()
    _refuse_pending(project, phase)
    _refuse(can_revise(project.workflow.status().phases, phase))
    project.run(lambda: project.workflow.revise(phase, REGENERATE_INSTRUCTION))
    return _background_notice(
        request,
        "Re-rendering the deployment from the current approved inputs; changes arrive as a "
        "proposal.",
    )


@router.post("/phases/{name}/deploy/send-to-code")
async def send_deploy_fix_to_code(
    request: Request,
    slug: str,
    name: str,
    diagnosis_id: Annotated[str, Form()] = "",
) -> Response:
    project, phase = project_of(request, slug), phase_of(name)
    _deploy_phase(phase)
    project.ensure_idle()
    if not diagnosis_id.strip():
        raise ProjectError(400, "Choose a code-owned diagnosis to send to the code phase.")
    _refuse_pending(project, phase)
    _refuse(can_revise(project.workflow.status().phases, Phase.CODE))
    project.run(lambda: project.workflow.send_to_code(diagnosis_id.strip(), Phase.DEPLOYMENT))
    return _background_notice(
        request,
        f"Sent diagnosis {diagnosis_id.strip()} to the code phase; its proposal will appear in "
        "the Code tab. The deployment becomes stale and is verified again afterwards.",
    )


@router.post("/phases/{name}/comment")
async def comment(
    request: Request,
    slug: str,
    name: str,
    address: Annotated[str, Form()] = "",
    message: Annotated[str, Form()] = "",
    mode: Annotated[str, Form()] = "",
) -> Response:
    """A comment on a diagram element: ask about it, or request a change focused on it."""
    project, phase = project_of(request, slug), phase_of(name)
    if not (TRACE_ID.match(address) or ELEMENT_ADDRESS.match(address)):
        raise ProjectError(400, "Comments need an element address such as class:Task or UC-1.")
    if not message.strip():
        raise ProjectError(400, "Write what you want to know or change.")
    if mode not in ("ask", "change"):
        raise ProjectError(400, "Choose Ask or Request change.")
    text = f"[focus: {address}] {message.strip()}"
    if mode == "change":
        _refuse(can_revise(project.workflow.status().phases, phase))
        project.run(lambda: project.workflow.revise(phase, text))
        notice = f"Working on a proposal for {address}; it appears here when it is ready."
        return render(request, "partials/notice.html", 202, message=notice)
    project.ensure_idle()
    answer = await project.workflow.ask(phase, text)
    return render(request, "partials/notice.html", message=answer)


def _refuse(reason: str | None) -> None:
    if reason is not None:
        raise GateError(reason)


def _deploy_phase(phase: Phase) -> None:
    if phase is not Phase.DEPLOYMENT:
        raise ProjectError(400, "This action is only available for the deployment phase.")


def _tests_phase(phase: Phase) -> None:
    if phase is not Phase.TESTS:
        raise ProjectError(400, "This action is only available for the tests phase.")


def _refuse_pending(project: Project, phase: Phase) -> None:
    if project.workflow.status().phases[phase].proposal_id is not None:
        raise GateError(f"{phase} has a pending proposal; accept or discard it first")


def _background_notice(request: Request, message: str) -> Response:
    return render(request, "partials/notice.html", 202, message=message)
