from typing import Annotated

from fastapi import APIRouter, Form, Request
from fastapi.responses import Response

from aise.web.app import render
from aise.web.projects import Project, ProjectError, ProjectRegistry
from aise.workflow import Phase

router = APIRouter(prefix="/p/{slug}")


def chat_response(request: Request, project: Project, status_code: int = 200) -> Response:
    messages = project.workflow.conversations.read("orchestrator")
    return render(
        request,
        "partials/chat.html",
        status_code,
        project=project,
        messages=messages,
        focus_phases=list(Phase),
    )


@router.get("/chat")
async def chat_panel(request: Request, slug: str) -> Response:
    registry: ProjectRegistry = request.app.state.projects
    return chat_response(request, registry.get(slug))


@router.post("/chat")
async def chat(
    request: Request,
    slug: str,
    message: Annotated[str, Form()] = "",
    focus: Annotated[str, Form()] = "",
) -> Response:
    registry: ProjectRegistry = request.app.state.projects
    project = registry.get(slug)
    if not message.strip():
        raise ProjectError(400, "Write a message first.")
    try:
        phase = Phase(focus) if focus else None
    except ValueError as exc:
        raise ProjectError(400, f"Unknown focus '{focus}'.") from exc
    project.start_chat(message.strip(), phase)
    return chat_response(request, project, 202)
