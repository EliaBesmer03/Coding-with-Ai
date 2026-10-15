from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from aise.web.events import sse_messages
from aise.web.projects import ProjectRegistry

router = APIRouter(prefix="/p/{slug}")


@router.get("/events")
async def events(request: Request, slug: str) -> StreamingResponse:
    registry: ProjectRegistry = request.app.state.projects
    project = registry.get(slug)
    stream = sse_messages(
        project,
        heartbeat_s=request.app.state.settings.heartbeat_s,
        disconnected=request.is_disconnected,
    )
    return StreamingResponse(
        stream,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
