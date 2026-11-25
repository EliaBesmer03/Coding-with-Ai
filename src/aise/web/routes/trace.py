from fastapi import APIRouter, Request
from fastapi.responses import Response

from aise.store.trace import ELEMENT_ADDRESS, TRACE_ID
from aise.web.app import render
from aise.web.projects import ProjectError, ProjectRegistry

router = APIRouter(prefix="/p/{slug}")
# artefact kind → the phase page that owns it (links in the trace drawer)
PHASE_OF_KIND = {
    "requirements": "requirements",
    "diagram": "design",
    "code": "code",
    "test": "tests",
    "deployment": "deployment",
}


@router.get("/trace/{trace_id}")
async def trace(request: Request, slug: str, trace_id: str) -> Response:
    """Where a requirement, use case or design element is defined and realised (C5)."""
    if not (TRACE_ID.match(trace_id) or ELEMENT_ADDRESS.match(trace_id)):
        raise ProjectError(400, f"'{trace_id}' is not a trace id (REQ-n, UC-n, diagram:Element).")
    registry: ProjectRegistry = request.app.state.projects
    project = registry.get(slug)
    index = project.workflow.workspace.trace_index()
    direct = {(ref.path, ref.line) for ref in index.where(trace_id)}
    coverage = next((gap for gap in index.uncovered() if gap.id == trace_id), None)
    return render(
        request,
        "partials/trace.html",
        project=project,
        trace_id=trace_id,
        definition=index.definition(trace_id),
        refs=index.realisations(trace_id),
        direct=direct,
        is_requirement=trace_id.startswith(("REQ-", "NFR-", "CON-")),
        coverage=coverage,
        phase_of_kind=PHASE_OF_KIND,
    )
