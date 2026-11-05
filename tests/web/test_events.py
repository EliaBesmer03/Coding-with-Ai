import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

from fastapi import Request
from fastapi.testclient import TestClient

from aise.web.app import create_app
from aise.web.events import sse_messages
from aise.web.projects import Project, ProjectRegistry
from aise.web.routes.events import events
from aise.workflow import Phase, WorkflowEvent

from .conftest import make_settings


def new_project(tmp_path: Path) -> Project:
    return ProjectRegistry(make_settings(tmp_path)).create("Todo", "A todo app")


async def collect_until(stream: AsyncIterator[str], marker: str, limit: int = 200) -> list[str]:
    messages: list[str] = []
    async for message in stream:
        messages.append(message)
        if marker in message or len(messages) >= limit:
            return messages
    return messages


def events_named(messages: list[str], name: str) -> list[str]:
    return [m for m in messages if m.startswith(f"event: {name}\n")]


async def test_starting_a_phase_streams_its_progress_in_order(tmp_path: Path) -> None:
    project = new_project(tmp_path)
    stream = sse_messages(project, heartbeat_s=5)
    assert (await anext(stream)).startswith(": connected")

    project.run(lambda: project.workflow.start(Phase.REQUIREMENTS))
    messages = await asyncio.wait_for(collect_until(stream, "in review"), timeout=10)
    await stream.aclose()

    activity = "".join(events_named(messages, "activity"))
    assert activity.index("requirements → working") < activity.index("commit")
    assert activity.index("commit") < activity.index("requirements → in review")
    assert events_named(messages, "rail")  # the rail is told to refresh


async def test_two_clients_get_the_same_events_and_leave_cleanly(tmp_path: Path) -> None:
    project = new_project(tmp_path)
    first, second = sse_messages(project), sse_messages(project)
    await anext(first)
    await anext(second)
    assert len(project.listeners) == 2

    project.publish(WorkflowEvent(kind="phase", phase=Phase.DESIGN, payload={"status": "working"}))
    one, two = await anext(first), await anext(second)
    await first.aclose()

    assert one == two
    assert len(project.listeners) == 1
    await second.aclose()
    assert project.listeners == set()


async def test_event_text_is_escaped(tmp_path: Path) -> None:
    project = new_project(tmp_path)
    stream = sse_messages(project)
    await anext(stream)

    project.publish(
        WorkflowEvent(kind="error", phase=Phase.CODE, payload={"message": "<script>x</script>"})
    )
    message = await anext(stream)
    await stream.aclose()

    assert "<script>" not in message
    assert "&lt;script&gt;" in message


async def test_proposal_decisions_refresh_the_rail_and_open_proposal_panel(
    tmp_path: Path,
) -> None:
    project = new_project(tmp_path)
    stream = sse_messages(project)
    await anext(stream)

    project.publish(
        WorkflowEvent(
            kind="proposal",
            phase=Phase.CODE,
            payload={"status": "accepted", "id": None},
        )
    )
    activity_message = await anext(stream)
    rail_message = await anext(stream)
    await stream.aclose()

    assert activity_message.startswith("event: activity\n")
    assert rail_message == "event: rail\ndata: refresh\n\n"


async def test_heartbeats_keep_the_connection_alive(tmp_path: Path) -> None:
    project = new_project(tmp_path)
    stream = sse_messages(project, heartbeat_s=0.05)
    await anext(stream)

    assert await asyncio.wait_for(anext(stream), timeout=2) == ": ping\n\n"
    await stream.aclose()


async def test_multi_line_fragments_stay_one_sse_message(tmp_path: Path) -> None:
    project = new_project(tmp_path)
    stream = sse_messages(project)
    await anext(stream)

    project.publish(
        WorkflowEvent(
            kind="agent", payload={"kind": "message", "agent": "x", "payload": {"content": "a\nb"}}
        )
    )
    message = await anext(stream)
    await stream.aclose()

    lines = message.rstrip("\n").split("\n")
    assert lines[0] == "event: activity"
    assert all(line.startswith("data: ") for line in lines[1:])
    assert message.endswith("\n\n")


async def test_events_route_returns_an_uncached_event_stream(tmp_path: Path) -> None:
    # TestClient buffers whole responses, so an endless stream is tested by calling the
    # endpoint directly; the stream content is covered by the sse_messages tests above.
    app = create_app(make_settings(tmp_path))
    registry: ProjectRegistry = app.state.projects
    registry.create("Todo", "x")

    async def receive() -> dict[str, str]:
        return {"type": "http.disconnect"}

    request = Request({"type": "http", "app": app, "method": "GET", "headers": []}, receive)
    response = await events(request, "todo")
    first = await anext(response.body_iterator)  # type: ignore[call-overload]

    assert response.media_type == "text/event-stream"
    assert response.headers["cache-control"] == "no-cache"
    assert first == ": connected\n\n"
    await response.body_iterator.aclose()  # type: ignore[attr-defined]
    assert registry.get("todo").listeners == set()


def test_project_page_subscribes_to_its_event_stream(client: TestClient) -> None:
    slug = (
        client.post("/projects", data={"name": "Todo", "description": "x"})
        .headers["location"]
        .removeprefix("/p/")
    )

    page = client.get(f"/p/{slug}").text

    assert f'sse-connect="/p/{slug}/events"' in page
    assert 'sse-swap="activity"' in page
    assert 'hx-trigger="sse:rail delay:50ms"' in page
