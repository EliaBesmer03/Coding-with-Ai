"""Server-Sent Events: a project's workflow events as HTML fragments for the browser."""

import asyncio
from collections.abc import AsyncGenerator, Awaitable, Callable

from aise.web.app import templates
from aise.web.projects import Item, Project
from aise.web.views import activity
from aise.workflow import WorkflowEvent

RAIL_EVENTS = {"phase", "stale", "error", "proposal"}


async def sse_messages(
    project: Project,
    heartbeat_s: float = 15.0,
    disconnected: Callable[[], Awaitable[bool]] | None = None,
) -> AsyncGenerator[str]:
    """`activity` messages (one escaped <li> per event) and `rail` refresh signals."""
    queue: asyncio.Queue[Item] = asyncio.Queue(maxsize=500)
    project.listeners.add(queue)
    try:
        yield ": connected\n\n"
        while True:
            try:
                event = await asyncio.wait_for(queue.get(), heartbeat_s)
            except TimeoutError:
                if disconnected is not None and await disconnected():
                    return
                yield ": ping\n\n"
                continue
            if not isinstance(event, WorkflowEvent):  # UI signal, e.g. "chat"
                yield format_sse(event, "refresh")
                continue
            line = templates.env.get_template("partials/event.html").render(item=activity(event))
            yield format_sse("activity", line)
            if event.kind in RAIL_EVENTS:
                yield format_sse("rail", "refresh")
    finally:
        project.listeners.discard(queue)


def format_sse(name: str, data: str) -> str:
    lines = data.splitlines() or [""]
    return f"event: {name}\n" + "".join(f"data: {line}\n" for line in lines) + "\n"
