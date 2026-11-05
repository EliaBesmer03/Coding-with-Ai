"""Proposals (P3): show them with before/after diffs, accept or discard (developer only), and
ask a phase agent to review its artefacts."""

from typing import Any, Protocol, runtime_checkable

from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse, Response

from aise.store import Workspace
from aise.web.app import render
from aise.web.projects import Project, ProjectError
from aise.web.routes.phases import phase_of, project_of, rail_response
from aise.workflow import GateError, Phase, Proposal, Reviews
from aise.workflow.phases import can_revise

router = APIRouter(prefix="/p/{slug}/phases/{name}")


@runtime_checkable
class Previews(Protocol):
    def preview(
        self, workspace: Workspace, proposal: Proposal, option: int
    ) -> list[tuple[str, str, str]]: ...


def proposal_context(project: Project, phase: Phase) -> dict[str, Any]:
    """Template variables for partials/proposal.html (also used by the Diagrams tab)."""
    proposal = project.workflow.proposal(phase)
    agent = project.workflow.agents.get(phase)
    options = []
    if proposal is not None:
        for index, option in enumerate(proposal.options):
            views: list[str] = []
            if isinstance(agent, Previews):
                changed = agent.preview(project.workflow.workspace, proposal, index)
                views = [path for path, _, _ in changed]
            options.append((index, option, views))
    return {"proposal": proposal, "options": options, "phase": phase}


@router.get("/proposal")
async def proposal_panel(request: Request, slug: str, name: str) -> Response:
    project, phase = project_of(request, slug), phase_of(name)
    return render(
        request, "partials/proposal.html", project=project, **proposal_context(project, phase)
    )


@router.get("/proposal/{option}/{side}/{path:path}")
async def proposal_view(
    request: Request, slug: str, name: str, option: int, side: str, path: str
) -> Response:
    """Plain text of one changed view before or after accepting (for the MergeView)."""
    project, phase = project_of(request, slug), phase_of(name)
    if side not in ("before", "after"):
        raise ProjectError(404, f"There is no side '{side}'.")
    proposal = project.workflow.proposal(phase)
    agent = project.workflow.agents.get(phase)
    if proposal is None or not 0 <= option < len(proposal.options):
        raise ProjectError(404, "There is no such proposal option.")
    if not isinstance(agent, Previews):
        raise ProjectError(404, f"The {phase} agent cannot preview proposals.")
    for view, before, after in agent.preview(project.workflow.workspace, proposal, option):
        if view == path:
            return PlainTextResponse(before if side == "before" else after)
    raise ProjectError(404, f"The proposal does not change {path}.")


@router.post("/proposal/accept/{option}")
async def accept(request: Request, slug: str, name: str, option: int) -> Response:
    project, phase = project_of(request, slug), phase_of(name)
    _pending(project, phase)
    project.ensure_idle()
    await project.workflow.accept_proposal(phase, option)
    return rail_response(request, project)


@router.post("/proposal/discard")
async def discard(request: Request, slug: str, name: str) -> Response:
    project, phase = project_of(request, slug), phase_of(name)
    project.ensure_idle()
    await project.workflow.discard_proposal(phase)
    return rail_response(request, project)


@router.post("/self-review")
async def self_review(request: Request, slug: str, name: str) -> Response:
    project, phase = project_of(request, slug), phase_of(name)
    reason = can_revise(project.workflow.status().phases, phase)
    if reason is not None:
        raise GateError(reason)
    if not isinstance(project.workflow.agents.get(phase), Reviews):
        raise ProjectError(400, f"The {phase} agent cannot review its artefacts.")
    project.run(lambda: project.workflow.review(phase))
    return rail_response(request, project, 202)


def _pending(project: Project, phase: Phase) -> None:
    if project.workflow.status().phases[phase].proposal_id is None:
        raise GateError(f"{phase} has no pending proposal")
